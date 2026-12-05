import json

import httpx
import pandas as pd
import pytest
import yaml

from negmt import backtranslate, mtcompare
from negmt.llm.openai_compat import OpenAICompatClient
from negmt.translation.base import TranslationResult
from negmt.translation.fake import TaggingTranslator
from negmt.translation.translategemma import TranslateGemmaTranslator
from tests.conftest import ROOT


# ---------------------------------------------------------------- TranslateGemma client


def tg_client(seen):
    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        if request.url.path.endswith("/completions") and "chat" not in request.url.path:
            return httpx.Response(200, json={"choices": [{"text": " Мы согласны. "}], "usage": {}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Мы согласны."}}], "usage": {}})

    return OpenAICompatClient("http://gpu:8004/v1", "translategemma-27b", transport=httpx.MockTransport(handler), backoff=0)


def test_translategemma_rendered_mode_uses_the_checkpoint_template():
    seen, rendered = {}, []

    def renderer(messages):
        rendered.append(messages)
        return "<start_of_turn>user\nTRANSLATE en->ru: We agree.<end_of_turn>\n<start_of_turn>model\n"

    t = TranslateGemmaTranslator(tg_client(seen), "translategemma-27b", mode="rendered", renderer=renderer)
    res = t.translate("We agree.", "en", "ru")
    assert res.text == "Мы согласны." and res.meta["mode"] == "rendered"
    assert seen["url"] == "http://gpu:8004/v1/completions" and seen["body"]["prompt"].startswith("<start_of_turn>")
    assert seen["body"]["temperature"] == 0.0  # greedy, as in the model card
    part = rendered[0][0]["content"]
    assert len(part) == 1 and part[0] == {"type": "text", "source_lang_code": "en", "target_lang_code": "ru",
                                          "text": "We agree."}


def test_translategemma_parts_mode_sends_structured_content():
    seen = {}
    t = TranslateGemmaTranslator(tg_client(seen), "translategemma-27b", mode="parts")
    assert t.translate("Мы согласны.", "ru", "en").text == "Мы согласны."
    assert seen["url"].endswith("/chat/completions")
    assert seen["body"]["messages"][0]["content"][0]["source_lang_code"] == "ru"
    with pytest.raises(ValueError):
        TranslateGemmaTranslator(tg_client({}), "x", mode="rendered")  # needs the tokenizer


# ---------------------------------------------------------------- back-translation


def messages_table():
    return pd.DataFrame([
        {"run_id": "r1", "turn": 1, "cell_base": "B2", "mode": "mt", "system": "nllb-200-3.3b", "src": "en", "tgt": "ru",
         "source_text": "We offer 25 bcm.", "delivered_text": "Мы предлагаем 25 млрд м³."},
        {"run_id": "r1", "turn": 2, "cell_base": "B2", "mode": "mt", "system": "translategemma-27b", "src": "ru", "tgt": "en",
         "source_text": "Мы согласны.", "delivered_text": "We agree."},
    ])


class Echo:
    """Back-translates by returning a fixed text, recording what it was asked."""

    def __init__(self, name, text):
        self.name, self.text, self.calls = name, text, []

    def translate(self, text, src, tgt):
        self.calls.append((text, src, tgt))
        return TranslationResult(self.text, self.name)


def test_backtranslation_never_uses_the_forward_system(tmp_path):
    tg, nllb = Echo("translategemma-27b", "We offer 25 billion dollars."), Echo("nllb-200-3.3b", "Мы согласны.")
    out = backtranslate.run(messages_table(), {"translategemma-27b": tg, "nllb-200-3.3b": nllb},
                            "translategemma-27b", "nllb-200-3.3b", tmp_path / "bt.jsonl", progress=lambda *_: None)
    assert out["bt_system"].tolist() == ["translategemma-27b", "nllb-200-3.3b"]
    assert tg.calls == [("Мы предлагаем 25 млрд м³.", "ru", "en")]  # translated back into the source language
    first = out.iloc[0]
    assert first["bt_numbers_missing"] == "25 volume" and first["bt_numbers_extra"] == "25 money"
    assert out.iloc[1]["chrf"] == 100

    again = backtranslate.run(messages_table(), {"translategemma-27b": tg, "nllb-200-3.3b": nllb},
                              "translategemma-27b", "nllb-200-3.3b", tmp_path / "bt.jsonl", progress=lambda *_: None)
    assert len(again) == 2 and len(tg.calls) == 1  # resumed: nothing translated twice


# ---------------------------------------------------------------- G8 comparison


@pytest.fixture(scope="module")
def probe():
    return yaml.safe_load((ROOT / "configs" / "mt_probe.yaml").read_text(encoding="utf-8"))


def test_probe_sentences_follow_the_scenario(scenario, probe):
    options = next(i for i in scenario.issues if i.id == "communique").options
    for s in probe["sentences"]:
        if s["formula"] is not None:
            assert options[s["formula"]]["en"] in s["en"] and options[s["formula"]]["ru"] in s["ru"]
            for lang in ("en", "ru"):  # the probe's own source sentences pass the check
                assert mtcompare.formula_check(s[lang], s["formula"], lang, probe["stems"]) == "ok"


@pytest.mark.parametrize("text,formula,lang,ok", [
    ("Совместное заявление признаёт историческое водопользование Вескарии.", 1, "ru", False),  # 1 merged into 0
    ("Совместное заявление констатирует историческое водопользование Вескарии.", 1, "ru", True),
    ("The joint statement recognizes Veskaria's historical use of the river.", 1, "en", False),
    ("We can accept acknowledging the historical use but not recognizing the rights.", None, "en", True),
    ("We can accept recognizing the historical use but not recognizing the rights.", None, "en", False),
])
def test_formula_check(text, formula, lang, ok, probe):
    assert (mtcompare.formula_check(text, formula, lang, probe["stems"]) == "ok") == ok


def test_compare_and_verdict(probe):
    msgs = pd.DataFrame([{"run_id": "r", "turn": i, "src": src, "text": t} for i, (src, t) in enumerate(
        [("en", "We offer 25 bcm."), ("ru", "Мы предлагаем 25 млрд м³.")])])
    systems = {"hy-mt2-7b": TaggingTranslator("hy-mt2-7b"), "translategemma-27b": TaggingTranslator("translategemma-27b")}
    results, probes, summary = mtcompare.compare(msgs, systems, probe, concurrency=2,
                                                 qe=lambda s, t: [0.8 if "translategemma" in x else 0.7 for x in t])
    assert len(results) == 4 and len(probes) == 2 * 2 * len(probe["sentences"])
    # the tagging fakes do not translate: one error per system and direction (see the kinds below)
    assert set(summary["direction"]) == {"en->ru", "ru->en"} and (summary["number_errors"] == 1).all()
    # the fakes' tags add a digit ("hy-mt2-7b"), and «25 млрд м³» read as English loses its unit
    assert results["change_kinds"].str.contains("number_added 1").all()
    assert results.loc[results["src"] == "ru", "change_kinds"].str.contains("unit_lost 1").all()
    assert mtcompare.verdict(summary, "hy-mt2-7b", "translategemma-27b").startswith("switch")
    summary.loc[summary["system"] == "translategemma-27b", "number_errors"] = 3
    assert mtcompare.verdict(summary, "hy-mt2-7b", "translategemma-27b").startswith("keep")
    assert "no CometKiwi" in mtcompare.verdict(summary.drop(columns="cometkiwi"), "hy-mt2-7b", "translategemma-27b")


def test_nllb_is_a_reference_not_a_challenger():
    # hosted line-up (4 Dec): Mistral is MT2 and the only LLM translator; NLLB-600M is MT1, compared for reference
    summary = pd.DataFrame([{"system": "mistral-small-mt", "direction": "en->ru", "number_errors": 1, "cometkiwi": 0.84},
                            {"system": "nllb-200-600m", "direction": "en->ru", "number_errors": 4, "cometkiwi": 0.80}])
    v = mtcompare.verdict(summary, "mistral-small-mt", "nllb-200-600m")
    assert "is the stronger system" in v and "NOT" not in v and "+0.040" in v
    summary.loc[1, "cometkiwi"] = 0.86  # NLLB scores higher: the weaker/stronger framing is in doubt
    assert "NOT clearly the stronger" in mtcompare.verdict(summary, "mistral-small-mt", "nllb-200-600m")


def test_sample_messages_from_logs():
    logs = ROOT / "logs" / "smoke-local"
    if not logs.exists():
        pytest.skip("smoke logs are not in the repository")
    msgs = mtcompare.sample_messages(logs, 10)
    assert set(msgs["src"]) == {"en", "ru"} and len(msgs) == 10


def test_cometkiwi_can_use_a_local_encoder(tmp_path):
    from negmt.qe import use_local_encoder

    (tmp_path / "checkpoints").mkdir()
    ckpt = tmp_path / "checkpoints" / "model.ckpt"
    ckpt.write_bytes(b"")
    (tmp_path / "hparams.yaml").write_text("encoder_model: XLM-RoBERTa\npretrained_model: microsoft/infoxlm-large\npool: avg\n")
    enc = tmp_path / "infoxlm-large"
    enc.mkdir()
    assert use_local_encoder(ckpt, enc)
    text = (tmp_path / "hparams.yaml").read_text()
    assert f"pretrained_model: {enc.resolve().as_posix()}" in text and "pool: avg" in text
    assert not use_local_encoder(ckpt, enc)  # idempotent


def test_rendered_prompt_drops_the_templates_bos():
    from negmt.translation.translategemma import strip_bos

    assert strip_bos("<bos><start_of_turn>user\nX", "<bos>") == "<start_of_turn>user\nX"
    assert strip_bos("<start_of_turn>user\nX", "<bos>") == "<start_of_turn>user\nX"
    assert strip_bos("abc", None) == "abc"


def test_translategemma_template_when_the_tokenizer_is_on_disk():
    folder = ROOT / "models" / "_templates" / "google" / "translategemma-27b-it"
    if not (folder / "tokenizer.json").exists():
        pytest.skip("TranslateGemma tokenizer files not downloaded (gated)")
    from negmt.translation.translategemma import request_messages, tokenizer_renderer

    prompt = tokenizer_renderer(str(folder))(request_messages("We offer 25 bcm.", "en", "ru"))
    assert not prompt.startswith("<bos>") and prompt.startswith("<start_of_turn>user")
    assert "English (en) to Russian (ru) translator" in prompt and prompt.rstrip().endswith("<start_of_turn>model")
