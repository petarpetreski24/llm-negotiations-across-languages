import json

import httpx
import pytest

from negmt.llm.openai_compat import LLMServerError, OpenAICompatClient


def ok(content, prompt_tokens=100, completion_tokens=20):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                     "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}})


def client(handler, **kw):
    return OpenAICompatClient("http://gpu:8000/v1/", "Qwen/Qwen3.8-27B", model="qwen3.8-27b",
                              transport=httpx.MockTransport(handler), backoff=0, **kw)


def test_request_shape_and_response():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return ok('{"a": 1}')

    c = client(handler, sampling={"top_p": 0.8}, extra_body={"chat_template_kwargs": {"enable_thinking": False}})
    resp = c.generate("SYSTEM", [{"role": "user", "content": "hi"}], {"type": "object"}, seed=7, temperature=0.7)

    body = seen["body"]
    assert seen["url"] == "http://gpu:8000/v1/chat/completions"
    assert body["model"] == "Qwen/Qwen3.8-27B"
    assert body["messages"][0] == {"role": "system", "content": "SYSTEM"}
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert body["seed"] == 7 and body["temperature"] == 0.7 and body["top_p"] == 0.8
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert resp.text == '{"a": 1}' and resp.input_tokens == 100 and resp.output_tokens == 20
    assert resp.model == "qwen3.8-27b"


def test_think_block_is_stripped():
    c = client(lambda r: ok('<think>planning...</think>\n{"a": 1}'))
    assert c.generate("s", [], {}).text == '{"a": 1}'


def test_retries_server_errors_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, text="busy") if len(calls) < 3 else ok("{}")

    assert client(handler).generate("s", [], {}).text == "{}"
    assert len(calls) == 3


def test_gives_up_after_max_retries():
    with pytest.raises(LLMServerError):
        client(lambda r: httpx.Response(500, text="boom"), max_retries=2).generate("s", [], {})


def test_client_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(400, text="bad schema")

    with pytest.raises(ValueError):
        client(handler).generate("s", [], {})
    assert len(calls) == 1


def test_llama_cpp_schema_style():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok("{}")

    client(handler, schema_style="json_object").generate("S", [], {"type": "object"})
    assert seen["response_format"] == {"type": "json_object", "schema": {"type": "object"}}
    with pytest.raises(ValueError):
        client(handler, schema_style="xml")


def test_json_mode_asks_only_for_valid_json():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return ok("{}")

    client(handler, schema_style="json_mode").generate("S", [], {"type": "object"})
    assert seen["response_format"] == {"type": "json_object"}


def test_rate_limit_is_waited_out_not_counted_as_a_failure():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, json={"error": "Rate limit exceeded"}) if len(calls) <= 6 else ok('{"a": 1}')

    c = client(handler, max_retries=1, rate_limit_wait=0)
    assert c.generate("S", [], {}).text == '{"a": 1}' and len(calls) == 7

    calls.clear()
    with pytest.raises(LLMServerError):  # past the allowed waits, 429 counts as an ordinary retryable failure
        client(lambda r: (calls.append(1), httpx.Response(429))[1], max_retries=1, rate_limit_wait=0,
               rate_limit_waits=2).generate("S", [], {})
    assert len(calls) == 4  # 2 waits + 2 attempts
