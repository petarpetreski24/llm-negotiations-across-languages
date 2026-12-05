import importlib.util
import json
import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest

from negmt.channel import Channel
from negmt.llm.openai_compat import OpenAICompatClient
from negmt.schemas import ChannelSpec
from negmt.translation.base import TranslationResult
from negmt.translation.nllb import NLLBServiceTranslator
from negmt.translation.openai_mt import OpenAIMTTranslator, clean_output
from tests.conftest import ROOT

spec = importlib.util.spec_from_file_location("mt_service", ROOT / "infra" / "mt_service.py")
mt_service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt_service)


def test_nllb_client_request_and_retry():
    seen, calls = {}, {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="busy")
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"text": "Привет.", "model": "nllb-600m", "sentences": 1})

    t = NLLBServiceTranslator("http://mt:8003/", name="nllb-200-600m", transport=httpx.MockTransport(handler), backoff=0)
    res = t.translate("Hello.", "en", "ru")
    assert seen == {"text": "Hello.", "src": "en", "tgt": "ru"}
    assert res.text == "Привет." and res.system == "nllb-200-600m" and res.meta["model"] == "nllb-600m"
    assert calls["n"] == 2


def test_nllb_client_does_not_retry_bad_requests():
    t = NLLBServiceTranslator("http://mt:8003", transport=httpx.MockTransport(lambda r: httpx.Response(400, json={})),
                              backoff=0)
    with pytest.raises(httpx.HTTPStatusError):
        t.translate("x", "en", "de")


def test_llm_translator_prompt_and_cleanup():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Перевод: «Мы согласны.»"}}]})

    client = OpenAICompatClient("http://mt:8002/v1", "tencent/Hy-MT2-7B", transport=httpx.MockTransport(handler))
    res = OpenAIMTTranslator(client, name="hy-mt2-7b", temperature=0.0).translate("We agree.", "en", "ru")
    assert seen["messages"] == [{"role": "user", "content":
                                 "Translate the following text into Russian. Note that you should only output the "
                                 "translated result without any additional explanation:\n\nWe agree."}]
    assert "response_format" not in seen and seen["temperature"] == 0.0
    assert res.text == "Мы согласны." and res.system == "hy-mt2-7b"


@pytest.mark.parametrize("raw, clean", [('"We agree."', "We agree."), ("Translation: Yes.", "Yes."), ("Да.", "Да.")])
def test_clean_output(raw, clean):
    assert clean_output(raw) == clean


def test_sentence_splitting():
    assert mt_service.split_sentences("We propose 5 years. Do you agree? «Да». 3.5 bcm is enough.") == [
        "We propose 5 years.", "Do you agree?", "«Да».", "3.5 bcm is enough."]
    assert mt_service.split_sentences("Мы предлагаем 35 млрд м³. Вы согласны?") == ["Мы предлагаем 35 млрд м³.", "Вы согласны?"]


def test_list_markers_are_kept_out_of_translation():
    text = "Our proposal:\n1. Fill in 3 years. Then review.\n2) 25 bcm.\n- Joint commission\n\nThank you."
    segs = mt_service.segment(text)
    assert segs == [("", ["Our proposal:"]), ("1. ", ["Fill in 3 years.", "Then review."]), ("2) ", ["25 bcm."]),
                    ("- ", ["Joint commission"]), ("", []), ("", ["Thank you."])]
    sentences = [s for _, ss in segs for s in ss]
    assert mt_service.rebuild(segs, [s.upper() for s in sentences]) == \
        "OUR PROPOSAL:\n1. FILL IN 3 YEARS. THEN REVIEW.\n2) 25 BCM.\n- JOINT COMMISSION\n\nTHANK YOU."


def test_nllb_input_is_cleaned_like_its_training_data():
    # NLLB dropped «quoted» phrases (smoke-finki-api4, 5 Dec); with straight quotes it keeps them
    assert mt_service.preprocess("Формулировка «принимает к сведению» неприемлема.") == \
        'Формулировка "принимает к сведению" неприемлема.'
    assert mt_service.preprocess("“Yes” — 35 bcm… a​b\tc") == '"Yes" - 35 bcm... a b c'
    segs, sentences = mt_service.prepare("1. «Да». Нет.\n2) “No”.")
    assert segs == [("1. ", ["«Да».", "Нет."]), ("2) ", ["“No”."])]  # markers and splitting unchanged
    assert sentences == ['"Да."', "Нет.", '"No."']  # Moses (en) also moves a full stop inside the quotes


class EchoEngine:
    model_name = "echo"

    def translate(self, text, src, tgt):
        return text.upper(), 1


def test_service_endpoints():
    server = ThreadingHTTPServer(("127.0.0.1", 0), mt_service.make_handler(EchoEngine()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert httpx.get(f"{base}/health").json() == {"ok": True, "model": "echo", "preprocess": mt_service.PREPROCESS}
        res = NLLBServiceTranslator(base, name="nllb").translate("da", "ru", "en")
        assert res.text == "DA" and res.meta["model"] == "echo" and res.meta["preprocess"] == mt_service.PREPROCESS
        assert httpx.post(f"{base}/translate", json={"text": "x", "src": "en", "tgt": "fr"}).status_code == 400
        assert httpx.post(f"{base}/translate", content=b"not json").status_code == 400
    finally:
        server.shutdown()


class UnitSwappingTranslator:
    """Turns cubic metres into dollars, as NLLB did once in the laptop smoke run."""
    name = "swap"

    def translate(self, text, src, tgt):
        return TranslationResult(text=text.replace("35 bcm", "35 миллиардов долларов"), system=self.name)


def test_channel_records_number_and_unit_changes():
    spec = ChannelSpec(mode="mt", system="swap")
    rec = Channel(spec, {"swap": UnitSwappingTranslator()}).deliver("We offer 35 bcm from 2027.", "en", "ru")
    assert rec.numbers_missing == ["35 volume"] and rec.numbers_extra == ["35 money"]
    ok = Channel(ChannelSpec(mode="none"), {}).deliver("35 bcm", "en", "en")
    assert ok.numbers_missing == [] and ok.numbers_extra == []


def _mt(content, finish="stop"):
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}]})

    client = OpenAICompatClient("http://mt:8002/v1", "mistral", transport=httpx.MockTransport(handler))
    return OpenAIMTTranslator(client, name="mistral-small-mt", temperature=0.0)


def test_llm_translation_cut_off_by_the_token_cap_is_delivered_and_flagged():
    from negmt.translation.roundtrip import RoundTripTranslator

    assert not _mt("Мы согласны.").translate("We agree.", "en", "ru").meta["truncated"]
    looping = _mt("Мы согласны, " * 50, finish="length")
    res = looping.translate("We agree.", "en", "ru")
    assert res.meta["truncated"] and res.text.startswith("Мы согласны")
    rec = Channel(ChannelSpec(mode="mt", system="m"), {"m": looping}).deliver("We agree.", "en", "ru")
    assert rec.truncated
    rt = RoundTripTranslator(looping, "ru").translate("We agree.", "en", "en")
    assert rt.meta["truncated"]


def test_empty_llm_translation_fails_the_run_instead_of_delivering_nothing():
    from negmt.translation.openai_mt import EmptyTranslation

    with pytest.raises(EmptyTranslation):
        _mt("  ").translate("We agree.", "en", "ru")
