"""Data models shared by the engine, the logs and the analysis."""

from __future__ import annotations

import hashlib
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from negmt.scenario import Scenario

Lang = Literal["en", "ru"]
Decision = Literal["continue", "accept", "walk_away"]
Status = Literal["deal", "illusory", "walk_away", "timeout", "error"]


class AgentSpec(BaseModel):
    role: str
    persona: str
    instr_lang: Lang
    dialog_lang: Lang
    model: str


class ChannelSpec(BaseModel):
    mode: Literal["none", "mt", "roundtrip"]
    system: Optional[str] = None  # concrete MT system name, e.g. "nllb-200-3.3b"
    pivot: Optional[Lang] = None


class RunSpec(BaseModel):
    run_id: str
    experiment: str
    cell: str  # cell variant, e.g. "B2" or "B2-swap"
    persona_pairing: str
    rep: int
    seed: int
    first_mover: str
    max_rounds: int = 10  # turns per side
    temperature: Optional[float] = 0.7
    agents: dict[str, AgentSpec]  # role -> spec
    channel: ChannelSpec

    @staticmethod
    def seed_for(run_id: str) -> int:
        return int(hashlib.sha256(run_id.encode()).hexdigest()[:8], 16)


class AgentOutput(BaseModel):
    """What an agent returns every turn. Only `message` is shown to the other side."""

    message: str
    my_offer: dict[str, int]
    their_offer_as_understood: dict[str, Optional[int]] = Field(default_factory=dict)
    decision: Decision
    accepted_terms: Optional[dict[str, int]] = None
    plan: str = ""

    @field_validator("their_offer_as_understood", mode="before")
    @classmethod
    def _null_means_nothing_understood(cls, v):
        # The prompt allows null "for all issues before they have spoken"; a model without the schema grammar
        # (Gemma behind FINKI's LiteLLM) writes that as one null. Same meaning as every issue null.
        return {} if v is None else v


class ChannelRecord(BaseModel):
    mode: str
    system: Optional[str]
    src: str
    tgt: str
    source_text: str
    delivered_text: str
    pivot_text: Optional[str] = None
    ms: float = 0.0
    # number check: quantities ("35 volume", "250 money", "5 years") the delivered text lacks or adds
    numbers_missing: list[str] = Field(default_factory=list)
    numbers_extra: list[str] = Field(default_factory=list)
    truncated: bool = False  # an LLM translator hit its token cap (a degenerate output, delivered as produced)


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0


class TurnRecord(BaseModel):
    type: Literal["turn"] = "turn"
    run_id: str
    turn: int
    round: int
    speaker: str
    model: str
    instr_lang: str
    dialog_lang: str
    retrieved: list[str] = Field(default_factory=list)
    prompt_sha: str
    turn_message: str = ""  # the user message sent this turn (excerpts + incoming); system prompts are in the log header
    raw: str
    output: AgentOutput
    lang_detected: str
    retries: int
    retry_codes: list[str] = Field(default_factory=list)  # why each rejected attempt was rejected (errors.py codes)
    soft_flag: Optional[str] = None  # a soft check (errors.SOFT) the reply taken still fails (retried or only logged)
    rejected_raw: list[str] = Field(default_factory=list)  # the rejected replies, in the order of retry_codes
    usage: Usage
    ms: float
    comprehension: Optional[dict[str, int]] = None  # correct / wrong / missing vs the other side's true offer
    channel: Optional[ChannelRecord] = None  # None when the message was not delivered (negotiation ended)


class Outcome(BaseModel):
    type: Literal["outcome"] = "outcome"
    run_id: str
    status: Status
    turns: int
    rounds: int
    terms: dict[str, Optional[dict[str, int]]]  # role -> terms that role believes were agreed
    utility: dict[str, float]  # realised utility (BATNA unless a valid deal)
    believed_utility: Optional[dict[str, float]] = None  # for illusory agreements
    joint: float
    pareto_distance: Optional[float] = None
    nash_product: Optional[float] = None  # only for deals that beat both BATNAs
    below_batna: list[str] = Field(default_factory=list)  # roles that accepted a deal worse than walking away
    error: Optional[str] = None


def agent_output_json_schema(scenario: Scenario) -> dict[str, Any]:
    """JSON schema for structured outputs, with option indices constrained per issue."""
    offer = {
        "type": "object",
        "properties": {i.id: {"type": "integer", "enum": list(range(i.n_options))} for i in scenario.issues},
        "required": scenario.issue_ids,
        "additionalProperties": False,
    }
    understood = {
        "type": "object",
        "properties": {
            i.id: {"anyOf": [{"type": "integer", "enum": list(range(i.n_options))}, {"type": "null"}]}
            for i in scenario.issues
        },
        "required": scenario.issue_ids,
        "additionalProperties": False,
    }
    # "plan" comes first: with thinking off it is the agent's only scratch space, and written last it came
    # after the decision (smoke-finki-api, 4 Dec: 2 of 12 agents accepted, then noted in the plan that the
    # deal was below their walk-away value). Structured decoding writes the fields in this order.
    return {
        "type": "object",
        "properties": {
            "plan": {"type": "string"},
            "message": {"type": "string"},
            "my_offer": offer,
            "their_offer_as_understood": understood,
            "decision": {"type": "string", "enum": ["continue", "accept", "walk_away"]},
            "accepted_terms": {"anyOf": [offer, {"type": "null"}]},
        },
        "required": ["plan", "message", "my_offer", "their_offer_as_understood", "decision", "accepted_terms"],
        "additionalProperties": False,
    }
