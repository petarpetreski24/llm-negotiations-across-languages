import json

import pytest

from negmt.agent import Agent, AgentFailure
from negmt.errors import SOFT, InvalidReply
from negmt.llm.fake import ScriptedLLM
from negmt.prompts import PlainPromptBuilder
from negmt.schemas import AgentSpec

OFFER = {"filling": 0, "release": 4, "compensation": 0, "electricity": 4, "monitoring": 3, "communique": 2}


def reply(message="Our proposal.", decision="continue", offer=OFFER, accepted=None, **extra):
    return json.dumps({"message": message, "my_offer": offer, "their_offer_as_understood": {},
                       "decision": decision, "accepted_terms": accepted, "plan": "p", **extra}, ensure_ascii=False)


def make(scenario, responses, lang="en"):
    spec = AgentSpec(role="aldoria", persona="dove", instr_lang="en", dialog_lang=lang, model="scripted")
    llm = ScriptedLLM(responses)
    return Agent(spec, scenario, llm, PlainPromptBuilder(), max_rounds=10), llm


def test_valid_reply(scenario):
    agent, _ = make(scenario, [reply()])
    turn = agent.act(1, None)
    assert turn.retries == 0 and turn.output.my_offer == OFFER
    assert turn.output.their_offer_as_understood == {i: None for i in scenario.issue_ids}
    assert len(agent.history) == 2


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        reply(offer={**OFFER, "filling": 9}),
        reply(decision="accept", accepted=None),
        reply(accepted=OFFER),  # accepted_terms with decision continue
        reply(message="Наше предложение"),  # wrong language for an English speaker
        reply(message="   "),
    ],
)
def test_invalid_reply_is_retried(scenario, bad):
    agent, llm = make(scenario, [bad, reply()])
    turn = agent.act(1, None)
    assert turn.retries == 1 and len(turn.retry_codes) == 1 and turn.retry_codes[0] not in SOFT
    assert turn.rejected_raw == [bad]  # logged, so the failing replies can be inspected (gate G1)
    assert "invalid" in llm.calls[1][-1]["content"]
    assert len(agent.history) == 2  # failed attempt not kept


def test_every_call_gets_its_own_seed(scenario):
    # one seed for every call made Qwen repeat earlier plans word for word (smoke-finki-api4, 5 Dec)
    def seeds(role, run_seed):
        spec = AgentSpec(role=role, persona="dove", instr_lang="en", dialog_lang="en", model="scripted")
        llm = ScriptedLLM(["not json", reply(), reply()])
        agent = Agent(spec, scenario, llm, PlainPromptBuilder(), max_rounds=10, seed=run_seed)
        agent.act(1, None)  # rejected attempt + retry
        agent.act(2, None)
        return llm.seeds

    first = seeds("aldoria", 1234)
    assert len(set(first)) == 3 and 1234 not in first  # turns and attempts differ
    assert seeds("aldoria", 1234) == first  # deterministic, so a replayed run finds its replies in the cache
    assert not set(seeds("veskaria", 1234)) & set(first)  # the other side samples with other seeds
    assert seeds("aldoria", None) == [None, None, None]


def test_gives_up_after_three_bad_replies(scenario):
    agent, _ = make(scenario, ["x", "y", "z"])
    with pytest.raises(AgentFailure) as failure:
        agent.act(1, None)
    assert "(not_json, not_json, not_json)" in str(failure.value) and "last reply: 'z'" in str(failure.value)


def test_russian_speaker(scenario):
    agent, _ = make(scenario, [reply(message="Наше предложение: #040432")], lang="ru")
    assert agent.act(1, None).lang_detected == "ru"


@pytest.mark.parametrize(
    "bad, code",
    [
        ("not json", "not_json"),
        (json.dumps({"message": "x"}), "schema"),
        (reply(offer={**OFFER, "filling": 9}), "invalid_offer"),
        (reply(decision="accept", accepted=None), "accept_without_terms"),
        (reply(accepted=OFFER), "terms_without_accept"),
        (reply(their_offer_as_understood={"filling": 9}), "invalid_option"),
        (reply(their_offer_as_understood={"dam": 1}), "unknown_issue"),
        (reply(message="   "), "empty_message"),
        (reply(message="Наше предложение"), "wrong_language"),
    ],
)
def test_rejections_carry_a_code(scenario, bad, code):
    agent, _ = make(scenario, [])
    with pytest.raises(InvalidReply) as err:
        agent.validate(bad)
    assert err.value.code == code


def test_retry_is_worded_in_the_instruction_language(scenario):
    from negmt import langcheck
    from negmt.prompts import TemplatePromptBuilder
    from tests.conftest import ROOT

    spec = AgentSpec(role="aldoria", persona="dove", instr_lang="ru", dialog_lang="ru", model="scripted")
    llm = ScriptedLLM([reply(message="Our proposal."), reply(message="Наше предложение.")])
    agent = Agent(spec, scenario, llm, TemplatePromptBuilder(ROOT / "configs"), max_rounds=10)
    assert agent.act(1, None).retries == 1
    retry = llm.calls[1][-1]["content"]
    assert "должно быть написано на русском языке" in retry and langcheck.detect(retry) == "ru"


class FixedRetriever:
    def __init__(self, hits):
        self.hits = hits

    def retrieve(self, query, k=3):
        return self.hits[:k]


def test_sections_already_shown_are_not_repeated(scenario):
    spec = AgentSpec(role="aldoria", persona="dove", instr_lang="en", dialog_lang="en", model="scripted")
    llm = ScriptedLLM([reply(their_offer_as_understood=dict(OFFER))] * 3)
    agent = Agent(spec, scenario, llm, PlainPromptBuilder(), max_rounds=10,
                  retriever=FixedRetriever([("a#c1", "A one."), ("a#c2", "A two."), ("a#c3", "A three.")]))
    first = agent.act(1, "Your proposal?")
    assert first.retrieved == ["a#c1", "a#c2", "a#c3"]
    agent.retriever.hits = [("a#c2", "A two."), ("a#c4", "A four."), ("a#c1", "A one.")]
    second = agent.act(2, "Another proposal?")
    assert second.retrieved == ["a#c4"] and "A four." in second.turn_message and "A two." not in second.turn_message
    agent.retriever.hits = [("a#c4", "A four.")]
    assert agent.act(3, "Final?").retrieved == []


def test_a_single_null_for_the_understood_offer_means_nothing_understood(scenario):
    agent, _ = make(scenario, [reply(their_offer_as_understood=None)])
    turn = agent.act(1, None)
    assert turn.retries == 0
    assert turn.output.their_offer_as_understood == {i: None for i in scenario.issue_ids}


SAME = ("We propose a three-year filling period and annual reports only; this remains our firm position for today, "
        "and we ask you to consider it carefully before you answer us.")


def test_a_repeated_message_is_retried_once_rephrased(scenario):
    U = {"their_offer_as_understood": dict(OFFER)}
    agent, _ = make(scenario, [reply(SAME), reply(SAME, **U), reply("A new wording of the same offer, for your consideration.", **U)])
    agent.act(1, None)
    turn = agent.act(2, "Their message.")
    assert turn.retries == 1 and turn.output.message.startswith("A new wording")
    assert turn.retry_codes == ["repeated_message"] and turn.soft_flag is None


def test_soft_checks_never_fail_a_run(scenario):
    agent, _ = make(scenario, [reply(SAME, their_offer_as_understood=dict(OFFER))] * 4)
    agent.act(1, None)
    turn = agent.act(2, "Their message.")  # repeated on every attempt: retried, then taken as it is
    assert turn.retries == agent.max_retries and turn.output.message == SAME
    assert turn.retry_codes == ["repeated_message"] * agent.max_retries
    assert turn.soft_flag == "repeated_message"  # logged, so the summary can count what the retries did not fix


def test_accepting_may_repeat_earlier_wording(scenario):
    agent, _ = make(scenario, [reply(SAME), reply(SAME, decision="accept", accepted=OFFER, their_offer_as_understood=dict(OFFER))])
    agent.act(1, None)
    assert agent.act(2, "We accept your offer.").retries == 0


def test_all_null_understood_offer_after_the_other_side_spoke_is_logged_not_retried(scenario):
    # a retry made Gemma invent options the other side had not proposed (smoke-finki-api5)
    agent, llm = make(scenario, [reply(), reply(their_offer_as_understood=dict(OFFER))])
    turn = agent.act(1, "We cannot accept conditions that ignore our people's right to water.")
    assert turn.retries == 0 and turn.retry_codes == [] and len(llm.seeds) == 1
    assert turn.output.their_offer_as_understood == {i: None for i in scenario.issue_ids}
    assert turn.soft_flag == "nothing_understood"  # still counted by the summary
    agent2, _ = make(scenario, [reply()])
    opening = agent2.act(1, None)
    assert opening.retries == 0 and opening.soft_flag is None  # opening turn: nothing to understand yet
