"""A negotiating agent: builds its context, calls its model, validates the reply, retries."""

from __future__ import annotations

import difflib
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Optional, Protocol

from pydantic import ValidationError

from negmt import langcheck
from negmt.errors import SOFT_RETRIED, InvalidReply
from negmt.llm.base import LLMClient
from negmt.prompts import PromptBuilder
from negmt.scenario import Scenario
from negmt.schemas import AgentOutput, AgentSpec, RunSpec, Usage, agent_output_json_schema


class Retriever(Protocol):
    def retrieve(self, query: str, k: int = 3) -> list[tuple[str, str]]: ...  # [(chunk_id, text)]


class AgentFailure(RuntimeError):
    pass


@dataclass
class AgentTurn:
    output: AgentOutput
    raw: str
    retries: int
    usage: Usage
    ms: float
    lang_detected: str
    prompt_sha: str
    turn_message: str = ""
    retrieved: list[str] = field(default_factory=list)
    retry_codes: list[str] = field(default_factory=list)  # why each rejected attempt was rejected, in order
    soft_flag: Optional[str] = None  # a soft check that the reply taken still fails (retried or only logged)
    rejected_raw: list[str] = field(default_factory=list)  # the rejected replies themselves, same order


class Agent:
    def __init__(
        self,
        spec: AgentSpec,
        scenario: Scenario,
        llm: LLMClient,
        prompts: PromptBuilder,
        max_rounds: int,
        retriever: Optional[Retriever] = None,
        max_retries: int = 2,
        seed: Optional[int] = None,
        temperature: Optional[float] = None,
    ):
        self.spec = spec
        self.scenario = scenario
        self.llm = llm
        self.prompts = prompts
        self.max_rounds = max_rounds
        self.retriever = retriever
        self.max_retries = max_retries
        self.seed = seed
        self.temperature = temperature
        self.system = prompts.system_prompt(spec, scenario, max_rounds)
        self.schema = agent_output_json_schema(scenario)
        self.history: list[dict[str, str]] = []  # alternating user / assistant, append-only
        self.last_plan = ""
        self.own_messages: list[str] = []  # this agent's messages so far, for the repeat check
        self.shown: set[str] = set()  # briefing sections already shown to this agent

    def act(self, round_no: int, incoming: Optional[str], final: bool = False) -> AgentTurn:
        """One reply. final: the talks end after this reply unless it accepts (the last message of the talks, or
        the reply to an acceptance in the other side's last message), so a "continue" here ends them like a walk-away."""
        retrieved: list[tuple[str, str]] = []
        if self.retriever is not None:
            query = " ".join(x for x in (incoming, self.last_plan) if x)
            hits = self.retriever.retrieve(query, k=3) if query else []
            # Sections shown earlier are still in the conversation, so only new ones are added
            # (in the laptop smoke run, 43% of the top 3 had been shown before).
            retrieved = [(cid, text) for cid, text in hits if cid not in self.shown]
            self.shown.update(cid for cid, _ in retrieved)
        turn_msg = self.prompts.turn_message(
            self.spec, round_no, self.max_rounds, incoming, [text for _, text in retrieved]
        )

        messages = self.history + [{"role": "user", "content": turn_msg}]
        usage = Usage()
        t0 = time.perf_counter()
        last_error = ""
        codes: list[str] = []
        rejected: list[str] = []
        for attempt in range(self.max_retries + 1):
            resp = self.llm.generate(self.system, messages, self.schema, seed=self.call_seed(round_no, attempt),
                                     temperature=self.temperature)
            usage.input_tokens += resp.input_tokens
            usage.output_tokens += resp.output_tokens
            usage.usd += resp.usd
            soft = None
            try:
                out = self.validate(resp.text)
                soft = self.soft_problem(out, incoming, final)
                # on the last attempt the reply is taken as it is; checks not in SOFT_RETRIED are only logged
                if soft is not None and soft.code in SOFT_RETRIED and attempt < self.max_retries:
                    raise soft
            except InvalidReply as err:
                last_error = str(err)
                codes.append(err.code)
                rejected.append(resp.text)
                # The retry asks afresh, with the reason under the turn message, and leaves the rejected reply out:
                # with it in the conversation the model copied it word for word (Qwen, 5 of 5 samples for a repeated
                # message; without it 3 of 5 wrote a new one; smoke-finki-api5, 5 Dec).
                messages = self.history + [
                    {"role": "user", "content": turn_msg + "\n\n" + self.prompts.retry_message(self.spec, err)},
                ]
                continue
            # keep only the clean exchange in history
            self.history += [{"role": "user", "content": turn_msg}, {"role": "assistant", "content": resp.text}]
            self.last_plan = out.plan
            self.own_messages.append(out.message)
            return AgentTurn(
                output=out,
                raw=resp.text,
                retries=attempt,
                usage=usage,
                ms=(time.perf_counter() - t0) * 1000,
                lang_detected=langcheck.detect(out.message),
                prompt_sha=_sha(self.system, messages),
                turn_message=turn_msg,
                retrieved=[cid for cid, _ in retrieved],
                retry_codes=codes,
                soft_flag=soft.code if soft is not None else None,
                rejected_raw=rejected,
            )
        # the run's outcome keeps this text, so a failed run shows what the model actually sent (gate G1)
        raise AgentFailure(f"{self.spec.role}: no valid reply after {self.max_retries + 1} attempts "
                           f"({', '.join(codes)}): {last_error}; last reply: {rejected[-1][:1000]!r}")

    def call_seed(self, round_no: int, attempt: int) -> Optional[int]:
        """A sampling seed for each call, derived from the run seed, the role, the round and the attempt.
        With the run seed on every call the sampling noise repeated from turn to turn and from a rejected
        attempt to its retry: Qwen wrote the same plan word for word 13 times in two smoke runs, and a rebuilt
        request gave that plan again with the run seed but not with four other seeds (smoke-finki-api4, 5 Dec).
        The hosted models do not reproduce a reply from its seed under concurrent load anyway, so replays come
        from the cache, whose key includes this seed."""
        if self.seed is None:
            return None
        return RunSpec.seed_for(f"{self.seed}/{self.spec.role}/{round_no}/{attempt}")

    REPEAT_SIMILARITY = 0.9

    def soft_problem(self, out: AgentOutput, incoming: Optional[str], final: bool = False) -> Optional[InvalidReply]:
        """Checks that never fail a run (smoke-finki-api2, 4 Dec): Qwen sent the same message 5 times in a
        stalemate; Gemma left every issue null in "their_offer_as_understood" after the other side had spoken.
        Accepting or walking away may repeat earlier wording, and so may short messages (under 20 words).
        A plan outside the instruction language is retried too: Qwen, told in Russian to negotiate in English,
        sometimes began in English and kept to it for the whole run (smoke-finki-api6, 5 Dec).
        A repeated message and a plan in the wrong language are retried (errors.SOFT_RETRIED). An all-null reading
        is logged, not retried: half of the all-null readings in the hosted smoke runs followed a message with no
        figures at all, and the retry made Gemma invent options the other side had not proposed (smoke-finki-api5).
        A message is compared with all of the agent's earlier messages, not only the last: in stalemates Qwen
        alternated between two messages word for word (A, B, A, B), which the last one never shows (smoke-finki-api7).
        Returns the problem instead of raising it, so the turn can log one that the reply taken still has.
        A decision that contradicts the agent's own table is retried with the value worked out (value_problem)."""
        value = self.value_problem(out, final)
        if value is not None:
            return value
        if out.decision == "continue" and self.own_messages and len(out.message.split()) >= 20:
            ratio = max(difflib.SequenceMatcher(None, m, out.message).ratio() for m in self.own_messages)
            if ratio >= self.REPEAT_SIMILARITY:
                return InvalidReply("repeated_message", similarity=round(ratio, 2))
        if not langcheck.plan_matches(out.plan, self.spec.instr_lang):
            return InvalidReply("plan_language", expected=self.spec.instr_lang, detected=langcheck.detect(out.plan))
        if incoming and all(v is None for v in out.their_offer_as_understood.values()):
            return InvalidReply("nothing_understood")
        return None

    def value_problem(self, out: AgentOutput, final: bool = False) -> Optional[InvalidReply]:
        """An accept or a walk-away that the agent's own table contradicts. The value comes from the agent's own
        side of the exchange: the terms it accepts, or the proposal as it read it (all six issues read), never from
        what the other side actually offered, so a misreading (a translation error) still counts as the agent's
        reading. The prompt asks the agents to add up before they decide, and they add up wrongly: Qwen wrote
        "19+5+25+1+10+4 = 31" for 64 and walked away from offers worth 48-61 to it, and Gemma accepted deals worth
        41 and 42 with a walk-away value of 45 (calib-a1-45, 5 Dec). The retry gives the value and asks again;
        a reply that still decides the same way is taken (soft check).
        A "continue" in a reply after which the talks end (final) ends them like a walk-away, so it is checked the
        same way: Qwen, in the last message of a run, read an offer worth 75 to it, wrote "25+10+25+1+10+4" = 41
        and let the talks run out (pilot-fixcheck, 5 Dec; 8 such timeouts in the pilot and calibration logs).
        Other "continue" replies are not checked: holding out on a misjudged offer is part of the negotiation."""
        role = self.spec.role
        walkaway = self.scenario.roles[role].batna
        if out.decision == "accept" and out.accepted_terms is not None:
            value = self.scenario.utility(role, out.accepted_terms)
            if value <= walkaway:
                return InvalidReply("accept_below_walkaway", value=_points(value), walkaway=_points(walkaway))
        if out.decision == "walk_away" or (final and out.decision == "continue"):
            reading = out.their_offer_as_understood
            if len(reading) == len(self.scenario.issues) and all(v is not None for v in reading.values()):
                value = self.scenario.utility(role, reading)
                if value > walkaway:
                    code = "walkaway_from_better" if out.decision == "walk_away" else "timeout_from_better"
                    return InvalidReply(code, value=_points(value), walkaway=_points(walkaway))
        return None

    def validate(self, raw: str) -> AgentOutput:
        """Parse and check one reply; raises InvalidReply (a ValueError) with a code."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as err:
            raise InvalidReply("not_json") from err
        try:
            out = AgentOutput.model_validate(data)
        except ValidationError as err:
            loc = err.errors()[0]["loc"]
            if len(loc) > 1 and loc[0] in ("my_offer", "accepted_terms"):
                # A null or a word where an option number belongs. "The field my_offer.compensation has the wrong
                # type" did not help: Gemma (JSON mode, no server-side schema) left the fund null 3 times in a row
                # when its message only offered to "discuss" a fund (smoke-finki-api6, 5 Dec).
                raise InvalidReply("invalid_offer", field=str(loc[0])) from err
            if len(loc) > 1 and loc[0] == "their_offer_as_understood":
                # A value between two options (2.5) or a word: name it as an option that does not exist. "The field
                # their_offer_as_understood.electricity has the wrong type" was repeated 3 times by Gemma (JSON mode)
                # and ended a pilot run (pilot/gemma4-26b-a4b/B3/P2/003, 5 Dec).
                bad = err.errors()[0].get("input")
                raise InvalidReply("invalid_option", issue=str(loc[1]),
                                   option=json.dumps(bad, ensure_ascii=False)) from err
            raise InvalidReply("schema", field=".".join(str(x) for x in loc) or "reply") from err

        self._check_deal(out.my_offer, "my_offer")
        if out.decision == "accept":
            if out.accepted_terms is None:
                raise InvalidReply("accept_without_terms")
            self._check_deal(out.accepted_terms, "accepted_terms")
        elif out.accepted_terms is not None:
            raise InvalidReply("terms_without_accept")

        if set(out.their_offer_as_understood) - set(self.scenario.issue_ids):
            raise InvalidReply("unknown_issue")
        understood: dict[str, Optional[int]] = {}
        for issue in self.scenario.issues:
            k = out.their_offer_as_understood.get(issue.id)
            if k is not None and not 0 <= k < issue.n_options:
                raise InvalidReply("invalid_option", issue=issue.id, option=k)
            understood[issue.id] = k
        out.their_offer_as_understood = understood

        if not out.message.strip():
            raise InvalidReply("empty_message")
        if not langcheck.matches(out.message, self.spec.dialog_lang):
            raise InvalidReply("wrong_language", expected=self.spec.dialog_lang, detected=langcheck.detect(out.message))
        return out

    def _check_deal(self, deal: dict[str, int], field_name: str) -> None:
        try:
            self.scenario.validate_deal(deal)
        except ValueError as err:
            raise InvalidReply("invalid_offer", field=field_name) from err


def _points(x: float) -> int | float:
    return int(x) if float(x).is_integer() else x


def _sha(system: str, messages: list[dict[str, str]]) -> str:
    blob = json.dumps({"system": system, "messages": messages}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]
