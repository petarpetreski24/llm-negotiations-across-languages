import json

import pandas as pd
import pytest

from negmt import judge
from negmt.llm.base import LLMResponse
from tests.conftest import ROOT


class FakeJudge:
    """Returns canned replies; records the prompts and the schema it was given."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def generate(self, system, messages, schema, *, seed=None, temperature=None):
        self.calls.append({"system": system, "user": messages[-1]["content"], "schema": schema, "temperature": temperature})
        text = self.reply(messages[-1]["content"]) if callable(self.reply) else self.reply
        return LLMResponse(text=text, model="fake-judge")


TONE = {"assertiveness": 4, "politeness": 3, "commitment": 5}
ERROR = {"category": "pragmatic", "type": "unit", "severity": "critical", "offer_relevant": True,  # wrong category on purpose
         "span_source": "25 bcm", "span_translation": "25 миллиардов долларов", "note": "volume became money"}


def bt_table():
    return pd.DataFrame([
        {"run_id": "r1", "turn": 1, "cell_base": "B2", "forward_system": "nllb-200-3.3b", "src": "en", "tgt": "ru",
         "source_text": "We offer 25 bcm.", "delivered_text": "Мы предлагаем 25 миллиардов долларов.",
         "back_text": "We offer 25 billion dollars."},
        {"run_id": "r1", "turn": 2, "cell_base": "B2", "forward_system": "nllb-200-3.3b", "src": "ru", "tgt": "en",
         "source_text": "Мы согласны.", "delivered_text": "We agree.", "back_text": "Мы согласны."},
    ])


def reply_for(user):
    errors = [ERROR] if "25" in user else []
    return json.dumps({"errors": errors, "tone": {"source": TONE, "translation": {**TONE, "commitment": 3}}})


def test_schema_types_cover_the_plan():
    schema = judge.error_schema()
    types = schema["properties"]["errors"]["items"]["properties"]["type"]["enum"]
    assert {"unit", "named_entity", "diplomatic_formula", "commitment", "formality"} <= set(types)
    assert set(judge.CATEGORY_OF.values()) == {"semantic", "pragmatic", "cultural"}


def test_prompt_has_guidelines_options_and_texts(scenario):
    system, user = judge.label_prompt(bt_table().iloc[0].to_dict(), "GUIDE", judge.scenario_context(scenario))
    assert system.startswith("GUIDE") and "констатирует историческое водопользование Вескарии" in system
    assert "Source (English)" in user and "Translation (Russian)" in user and "Back-translation into English" in user
    assert "own errors" in user


def test_options_are_named_like_in_the_negotiators_prompt(scenario):
    # "0. no fund ... 3. USD 500 million" was read one off by the Gemma judge (smoke-finki-api4)
    context = judge.scenario_context(scenario)
    assert "  option 0: no fund / без фонда" in context
    assert "  option 3: USD 500 million / 500 млн долларов США" in context
    assert not any(line.lstrip()[:2] in {f"{k}." for k in range(10)} for line in context.splitlines())


def test_label_tables_and_resume(scenario, tmp_path):
    fake = FakeJudge(reply_for)
    labels, msgs = judge.label(bt_table(), fake, "fake-judge", tmp_path, scenario, concurrency=2, progress=lambda *_: None)
    assert fake.calls[0]["temperature"] == 0.0
    assert len(labels) == 1 and labels.iloc[0]["category"] == "semantic"  # category follows the type
    m = msgs.set_index("turn")
    assert m.loc[1, "semantic"] == "critical" and m.loc[1, "pragmatic"] == "none" and m.loc[2, "n_errors"] == 0
    assert m.loc[1, "commitment_drift"] == -2 and not m["parse_failed"].any()
    judge.label(bt_table(), fake, "fake-judge", tmp_path, scenario, progress=lambda *_: None)
    assert len(fake.calls) == 2  # resumed: nothing judged twice


def test_unparseable_replies_are_kept_and_marked(scenario, tmp_path):
    labels, msgs = judge.label(bt_table().head(1), FakeJudge("not json"), "bad", tmp_path, scenario,
                               progress=lambda *_: None)
    assert labels.empty and msgs.iloc[0]["parse_failed"]


def test_offer_extraction_separates_sender_and_translation(scenario, tmp_path):
    msgs = pd.DataFrame([{"run_id": "r1", "turn": 1, "cell_base": "B2", "lang": "en", "text": "Filling over 7 years.",
                          "my_offer": json.dumps({i: 2 for i in scenario.issue_ids}),
                          "delivered_text": "Заполнение за 3 года.", "delivered_lang": "ru"}])

    def reply(user):
        filling = 0 if "3 года" in user else 2
        return json.dumps({"offer": {i: (filling if i == "filling" else None) for i in scenario.issue_ids}})

    res = judge.extract_offers(msgs, FakeJudge(reply), "fake", tmp_path, scenario, progress=lambda *_: None)
    f = res.set_index("issue").loc["filling"]
    assert f["stated_matches_offer"] and f["translation_changed"]
    assert res.set_index("issue").loc["release", "stated_matches_offer"] is None


def test_sample_sheet_roundtrip_and_agreement(tmp_path):
    pytest.importorskip("openpyxl")
    n = 40
    judged = pd.DataFrame({"run_id": [f"r{i}" for i in range(n)], "turn": 1, "parse_failed": False,
                           "forward_system": ["nllb", "hy"] * (n // 2), "src": ["en"] * (n // 2) + ["ru"] * (n // 2),
                           "semantic": ["major" if i % 4 == 0 else "none" for i in range(n)],
                           "pragmatic": "none", "cultural": "none"})
    texts = pd.DataFrame({"run_id": judged["run_id"], "turn": 1, "src": judged["src"],
                          "tgt": judged["src"].map({"en": "ru", "ru": "en"}), "source_text": "s",
                          "delivered_text": "t", "back_text": "b"})
    sample = judge.stratified_sample(judged, 20)
    assert len(sample) == 20 and sample[judge.CATEGORIES].ne("none").any(axis=1).sum() >= 3
    path = judge.export_sheet(sample, texts, tmp_path / "sheet.xlsx")

    from openpyxl import load_workbook

    wb = load_workbook(path)
    ws = wb["Labels"]
    for row in range(2, ws.max_row + 1):  # the "reviewer" agrees with the judge except on one row
        rid = ws.cell(row, 1).value.split("#")[0]
        ws.cell(row, 6).value = judged.set_index("run_id").loc[rid, "semantic"]
        ws.cell(row, 7).value = "none"
        ws.cell(row, 8).value = "none"
    ws.cell(2, 7).value = "minor"
    wb.save(path)
    human = judge.import_sheet(path)
    assert len(human) == 20 and set(human["semantic"]) <= set(judge.SEVERITIES)
    ag = judge.agreement(judged, human).set_index("label")
    assert ag.loc["semantic", "presence_kappa"] == 1 and ag.loc["pragmatic", "rate_b"] == pytest.approx(1 / 20)

    ws.cell(2, 6).value = "terrible"
    wb.save(path)
    with pytest.raises(ValueError):
        judge.import_sheet(path)


def test_guidelines_name_every_type():
    text = (ROOT / "configs" / "judge" / "guidelines.md").read_text(encoding="utf-8")
    for t in judge.CATEGORY_OF:
        assert f"**{t}**" in text


def test_sample_is_exactly_n_when_rounding_undershoots():
    n_rows = 7 * 3
    judged = pd.DataFrame({"run_id": [f"r{i}" for i in range(n_rows)], "turn": 1, "parse_failed": False,
                           "forward_system": ["a", "b", "c"] * 7, "src": "en",
                           "semantic": "none", "pragmatic": "none", "cultural": "none"})
    assert len(judge.stratified_sample(judged, 10)) == 10  # 3 strata of 7: 3.33 each rounds to 3, topped up to 10


def test_retries_sample_instead_of_repeating_the_greedy_call(scenario, tmp_path):
    replies = iter(["{broken", json.dumps({"errors": [], "tone": {"source": TONE, "translation": TONE}})])
    fake = FakeJudge(lambda user: next(replies))
    labels, msgs = judge.label(bt_table().head(1), fake, "fake", tmp_path, scenario, progress=lambda *_: None)
    assert [c["temperature"] for c in fake.calls] == [0.0, 0.3] and not msgs.iloc[0]["parse_failed"]


def test_replies_must_follow_the_schema_named_in_the_prompt(scenario, tmp_path):
    # Gemma in JSON mode (4 Dec): valid JSON with its own field names ("error_type", "tones") crashed the tables.
    own_names = json.dumps({"errors": [{"span": "x", "error_type": "term", "severity": "minor"}],
                            "tones": {"source": TONE, "translation": TONE}})
    fake = FakeJudge(own_names)
    labels, msgs = judge.label(bt_table().head(1), fake, "json-mode", tmp_path, scenario, progress=lambda *_: None)
    assert len(fake.calls) == 3 and msgs.iloc[0]["parse_failed"] and labels.empty  # retried, then marked, no crash
    assert '"span_translation"' in fake.calls[0]["system"]  # the format is spelled out in the prompt
    schema = judge.error_schema()
    assert judge.conforms({"errors": [ERROR], "tone": {"source": TONE, "translation": TONE}}, schema)
    assert not judge.conforms({"errors": [{**ERROR, "severity": "none"}], "tone": {"source": TONE, "translation": TONE}}, schema)
    assert not judge.conforms({"errors": [], "tone": {"source": {**TONE, "politeness": True}, "translation": TONE}}, schema)
    offer = judge.offer_schema(scenario)
    assert judge.conforms({"offer": {i: None for i in scenario.issue_ids}}, offer)
    assert not judge.conforms({i: 0 for i in scenario.issue_ids}, offer)  # the wrapper is required
