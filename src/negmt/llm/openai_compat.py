"""Client for OpenAI-compatible chat servers: vLLM on the FINKI GPUs, llama.cpp or Ollama on a laptop, or a hosted API.

Structured output is requested with `response_format` (JSON schema), which vLLM enforces
with guided decoding; llama.cpp's server wants the older `json_object` + `schema` form
(`schema_style: json_object` in configs/models.yaml). `schema_style: json_mode` asks only for valid JSON
(the fields come from the prompt, and the runner validates and re-asks): Gemma 4 26B-A4B behind FINKI's
LiteLLM loops on whitespace under the strict schema grammar (probed 4 Dec 2026). A hosted key's rate limit
(HTTP 429) is waited out separately from the ordinary retries. Model-specific switches (e.g. Qwen's `chat_template_kwargs:
{"enable_thinking": false}`) and sampling defaults come from configs/models.yaml.
"""

from __future__ import annotations

import re
import time
from typing import Any, Optional

import httpx

from negmt.llm.base import LLMResponse

_THINK = re.compile(r"<think>.*?</think>\s*", re.S)
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


class LLMServerError(RuntimeError):
    pass


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        served_name: str,
        model: Optional[str] = None,
        *,
        api_key: str = "EMPTY",
        sampling: Optional[dict[str, Any]] = None,
        extra_body: Optional[dict[str, Any]] = None,
        max_tokens: int = 1024,
        schema_style: str = "json_schema",
        timeout: float = 180.0,
        max_retries: int = 4,
        backoff: float = 2.0,
        rate_limit_wait: float = 15.0,
        rate_limit_waits: int = 20,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.rate_limit_wait = rate_limit_wait      # seconds; grows to 4x on repeated 429s (per-minute limits)
        self.rate_limit_waits = rate_limit_waits    # 429s waited out per call before counting as failures
        self.base_url = base_url.rstrip("/")
        self.served_name = served_name
        self.model = model or served_name
        self.sampling = dict(sampling or {})
        self.extra_body = dict(extra_body or {})
        self.max_tokens = max_tokens
        if schema_style not in ("json_schema", "json_object", "json_mode"):
            raise ValueError(f"unknown schema_style {schema_style!r}")
        self.schema_style = schema_style
        self.max_retries = max_retries
        self.backoff = backoff
        self._http = httpx.Client(
            timeout=timeout, transport=transport, headers={"Authorization": f"Bearer {api_key}"}
        )

    @property
    def settings(self) -> dict[str, Any]:
        """Everything besides the prompt, seed and temperature that shapes a reply (part of the cache key)."""
        return {"served_name": self.served_name, "sampling": self.sampling, "extra_body": self.extra_body,
                "max_tokens": self.max_tokens, "schema_style": self.schema_style}

    # -- generic chat call (also used by LLM-based translators) --

    def chat(self, messages: list[dict[str, Any]], **params: Any) -> tuple[str, dict[str, int], float]:
        return self._post("chat/completions", {"messages": messages}, params)

    def complete(self, prompt: str, **params: Any) -> tuple[str, dict[str, int], float]:
        """Plain text completion of an already formatted prompt (e.g. one rendered with the model's own chat template)."""
        return self._post("completions", {"prompt": prompt}, params)

    def _post(self, endpoint: str, payload: dict[str, Any], params: dict[str, Any]) -> tuple[str, dict[str, int], float]:
        body = {"model": self.served_name, **payload, "max_tokens": self.max_tokens}
        body.update(self.sampling)
        body.update(self.extra_body)
        body.update({k: v for k, v in params.items() if v is not None})

        t0 = time.perf_counter()
        last: Exception | None = None
        waits = 0
        attempt = 0
        while attempt <= self.max_retries:
            try:
                r = self._http.post(f"{self.base_url}/{endpoint}", json=body)
                if r.status_code == 429 and waits < self.rate_limit_waits:  # per-minute key limits: wait, don't fail
                    waits += 1
                    time.sleep(self.rate_limit_wait * min(waits, 4))
                    continue
                if r.status_code in _RETRY_STATUS:
                    raise LLMServerError(f"HTTP {r.status_code}: {r.text[:200]}")
                if r.status_code >= 400:  # client errors are not retried
                    raise ValueError(f"HTTP {r.status_code}: {r.text[:500]}")
                data = r.json()
                choice = data["choices"][0]
                text = (choice["message"].get("content") if "message" in choice else choice.get("text")) or ""
                usage = data.get("usage") or {}
                return (
                    _THINK.sub("", text).strip(),
                    {"in": int(usage.get("prompt_tokens", 0)), "out": int(usage.get("completion_tokens", 0)),
                     "truncated": int(choice.get("finish_reason") == "length")},  # stopped by max_tokens
                    (time.perf_counter() - t0) * 1000,
                )
            except (httpx.TransportError, LLMServerError) as err:
                last = err
                if attempt < self.max_retries:
                    time.sleep(self.backoff * (2**attempt))
                attempt += 1
        raise LLMServerError(f"{self.model}: gave up after {self.max_retries + 1} attempts: {last}")

    # -- negotiator interface --

    def generate(self, system, messages, schema, *, seed=None, temperature=None) -> LLMResponse:
        full = [{"role": "system", "content": system}] + list(messages)
        if self.schema_style == "json_object":  # llama.cpp server: {"type": "json_object", "schema": ...}
            fmt = {"type": "json_object", "schema": schema}
        elif self.schema_style == "json_mode":  # any valid JSON; the fields come from the prompt, the runner validates
            fmt = {"type": "json_object"}
        else:  # vLLM and the OpenAI API
            fmt = {"type": "json_schema", "json_schema": {"name": "agent_output", "schema": schema, "strict": True}}
        text, usage, ms = self.chat(
            full,
            response_format=fmt,
            seed=seed,
            temperature=temperature,
        )
        return LLMResponse(text=text, model=self.model, input_tokens=usage["in"], output_tokens=usage["out"], ms=ms)

    def models(self) -> list[dict[str, Any]]:
        """What the server says it serves; vLLM adds the checkpoint it loaded as "root"."""
        r = self._http.get(f"{self.base_url}/models")
        r.raise_for_status()
        return r.json().get("data", [])

    def close(self) -> None:
        self._http.close()
