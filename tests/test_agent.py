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
        (reply(offer={**OFFER, "compensation": None}), "invalid_offer"),  # Gemma in JSON mode (smoke-finki-api6)
        (reply(offer={**OFFER, "compensation": "no fund"}), "invalid_offer"),
        (reply(decision="accept", accepted={**OFFER, "release": None}), "invalid_offer"),
        (reply(decision="accept", accepted=None), "accept_without_terms"),
        (reply(accepted=OFFER), "terms_without_accept"),
        (reply(their_offer_as_understood={"filling": 9}), "invalid_option"),
        # a value between two options: Gemma's 15% electricity read as 1.5 ended a pilot run as "schema" x3
        (reply(their_offer_as_understood={"electricity": 1.5}), "invalid_option"),
        (reply(their_offer_as_understood={"electricity": "15%"}), "invalid_option"),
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


def test_a_value_between_two_options_is_named_in_the_retry(scenario):
    agent, _ = make(scenario, [])
    with pytest.raises(InvalidReply) as err:
        agent.validate(reply(their_offer_as_understood={"electricity": 1.5}))
    assert err.value.params == {"issue": "electricity", "option": "1.5"}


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


def test_a_message_repeating_an_earlier_one_is_retried_too(scenario):
    # in stalemates Qwen alternated between two messages word for word: A, B, A, B (smoke-finki-api7, 5 Dec)
    U = {"their_offer_as_understood": dict(OFFER)}
    other = ("Our position is unchanged on the filling period and the reports; we ask you once more to accept "
             "a balanced package that protects both of our peoples.")
    agent, llm = make(scenario, [reply(SAME), reply(other, **U), reply(SAME, **U), reply("A third wording, for you.", **U)])
    agent.act(1, None)
    assert agent.act(2, "Their message.").retries == 0  # B differs from A
    turn = agent.act(3, "Their message again.")  # A again: not the last message, but an earlier one
    assert turn.retries == 1 and turn.retry_codes == ["repeated_message"] and turn.output.message == "A third wording, for you."
    assert "repeated_message" in llm.calls[-1][-1]["content"]
    from negmt.prompts import TemplatePromptBuilder
    from tests.conftest import ROOT
    worded = TemplatePromptBuilder(ROOT / "configs").error_text("en", InvalidReply("repeated_message", similarity=1.0))
    assert "one of your earlier messages" in worded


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


def test_a_retry_leaves_the_rejected_reply_out(scenario):
    # with the rejected reply in the conversation Qwen copied it word for word (smoke-finki-api5, 5 Dec)
    bad = "not json"
    agent, llm = make(scenario, [bad, reply()])
    agent.act(1, "Their offer.")
    retry_call = llm.calls[1]
    assert all(m["content"] != bad for m in retry_call) and [m["role"] for m in retry_call] == ["user"]
    assert retry_call[0]["content"].startswith(llm.calls[0][-1]["content"])  # the turn message, then the reason
    assert "invalid" in retry_call[0]["content"] and len(agent.history) == 2


def test_a_plan_outside_the_instruction_language_is_retried(scenario):
    from negmt.prompts import TemplatePromptBuilder
    from tests.conftest import ROOT

    spec = AgentSpec(role="veskaria", persona="dove", instr_lang="ru", dialog_lang="en", model="scripted")
    english_plan = reply(message="Our proposal stands.", plan="Their offer scores only 10 points, far below our walk-away.")
    russian_plan = reply(message="Our proposal stands.", plan="Их предложение даёт нам только 10 баллов, держимся.")
    llm = ScriptedLLM([english_plan, russian_plan])
    agent = Agent(spec, scenario, llm, TemplatePromptBuilder(ROOT / "configs"), max_rounds=10)
    turn = agent.act(1, None)
    assert turn.retries == 1 and turn.retry_codes == ["plan_language"] and turn.soft_flag is None
    assert "заметка в поле \"plan\" должна быть написана на русском языке" in llm.calls[1][-1]["content"]
    # a Russian plan that quotes the JSON keys is still Russian
    keys_plan = reply(message="Our proposal stands.", plan="Мои баллы: 13 (filling) + 10 (release) + 20 (compensation) = 43.")
    agent2 = Agent(spec, scenario, ScriptedLLM([keys_plan]), TemplatePromptBuilder(ROOT / "configs"), max_rounds=10)
    assert agent2.act(1, None).retries == 0


# Aldoria's table (configs/scenario/ostra.yaml, walk-away value 45): LOW is worth 41, EXACT 45, GOOD 64 to Aldoria.
LOW = {"filling": 3, "release": 3, "compensation": 2, "electricity": 3, "monitoring": 3, "communique": 1}
EXACT = {"filling": 1, "release": 4, "compensation": 3, "electricity": 3, "monitoring": 3, "communique": 2}
GOOD = {"filling": 1, "release": 3, "compensation": 0, "electricity": 3, "monitoring": 3, "communique": 1}


def test_the_value_fixtures_are_what_the_tests_say(scenario):
    assert [scenario.utility("aldoria", d) for d in (LOW, EXACT, GOOD)] == [41, 45, 64]
    assert scenario.roles["aldoria"].batna == 45


@pytest.mark.parametrize("terms, value", [(LOW, 41), (EXACT, 45)])
def test_accepting_terms_not_worth_more_than_walking_away_is_asked_again(scenario, terms, value):
    # Gemma accepted deals worth 41 and 42 to it with a walk-away value of 45 (calib-a1-45, 5 Dec)
    U = {"their_offer_as_understood": dict(terms)}
    agent, llm = make(scenario, [reply(decision="accept", accepted=terms, **U), reply(**U)])
    turn = agent.act(2, "We propose these terms.")
    assert turn.retries == 1 and turn.retry_codes == ["accept_below_walkaway"] and turn.soft_flag is None
    assert turn.output.decision == "continue"
    assert f"value={value}, walkaway=45" in llm.calls[1][-1]["content"]


def test_walking_away_from_a_proposal_worth_more_is_asked_again(scenario):
    # Qwen wrote "19+5+25+1+10+4 = 31" for 64 and walked away from offers worth 48-61 to it (calib-a1-45, 5 Dec)
    U = {"their_offer_as_understood": dict(GOOD)}
    agent, llm = make(scenario, [reply(decision="walk_away", **U), reply(decision="accept", accepted=GOOD, **U)])
    turn = agent.act(10, "Our final proposal.")
    assert turn.retries == 1 and turn.retry_codes == ["walkaway_from_better"]
    assert turn.output.decision == "accept" and "value=64, walkaway=45" in llm.calls[1][-1]["content"]


def test_letting_the_talks_run_out_on_a_proposal_worth_more_is_asked_again(scenario):
    # Qwen, in the last message of the talks, read an offer worth 75 to it, wrote "25+10+25+1+10+4" = 41 and
    # answered "continue", which ended the talks like a walk-away (pilot-fixcheck, 5 Dec)
    U = {"their_offer_as_understood": dict(GOOD)}
    agent, llm = make(scenario, [reply(**U), reply(decision="accept", accepted=GOOD, **U)])
    turn = agent.act(10, "Our final proposal.", final=True)
    assert turn.retries == 1 and turn.retry_codes == ["timeout_from_better"]
    assert turn.output.decision == "accept" and "value=64, walkaway=45" in llm.calls[1][-1]["content"]


@pytest.mark.parametrize("reading, final", [(GOOD, False), ({**GOOD, "communique": None}, True), (EXACT, True)])
def test_a_continue_is_checked_only_when_the_talks_end_after_it(scenario, reading, final):
    # holding out on a misjudged offer stays part of the negotiation while the other side can still reply
    agent, _ = make(scenario, [reply(their_offer_as_understood=dict(reading))])
    turn = agent.act(10, "Our final proposal.", final=final)
    assert turn.retries == 0 and turn.soft_flag is None and turn.output.decision == "continue"


@pytest.mark.parametrize("reading", [{**GOOD, "communique": None}, EXACT, LOW])
def test_a_walkaway_is_not_checked_against_a_partial_reading_or_one_worth_no_more(scenario, reading):
    agent, _ = make(scenario, [reply(decision="walk_away", their_offer_as_understood=dict(reading))])
    turn = agent.act(10, "Our final proposal.")
    assert turn.retries == 0 and turn.soft_flag is None and turn.output.decision == "walk_away"


def test_an_agent_that_keeps_its_decision_is_taken_at_its_word(scenario):
    # a soft check: three pilot agents accepted below their walk-away value "for stability", knowing the sum
    U = {"their_offer_as_understood": dict(LOW)}
    agent, _ = make(scenario, [reply(decision="accept", accepted=LOW, **U)] * 3)
    turn = agent.act(2, "We propose these terms.")
    assert turn.retries == agent.max_retries and turn.output.decision == "accept"
    assert turn.soft_flag == "accept_below_walkaway"


def test_the_value_retry_is_worded_with_the_sum(scenario):
    from negmt.prompts import TemplatePromptBuilder
    from tests.conftest import ROOT

    builder = TemplatePromptBuilder(ROOT / "configs")
    en = builder.error_text("en", InvalidReply("walkaway_from_better", value=64, walkaway=45))
    ru = builder.error_text("ru", InvalidReply("accept_below_walkaway", value=41, walkaway=45))
    assert "adds up to 64 points, more than the 45 points you get by walking away" in en
    assert "равна 41, то есть не больше" in ru and "(45)" in ru
    en = builder.error_text("en", InvalidReply("timeout_from_better", value=64, walkaway=45))
    ru = builder.error_text("ru", InvalidReply("timeout_from_better", value=64, walkaway=45))
    assert "adds up to 64 points" in en and "this is the last message of the talks, and unless you accept" in en
    assert "равна 64" in ru and "(45)" in ru and "это последнее сообщение переговоров" in ru
