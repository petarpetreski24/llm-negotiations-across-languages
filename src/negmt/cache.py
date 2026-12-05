"""Content-addressed cache of model responses, so reruns and re-analysis never call a model twice."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from negmt.llm.base import LLMResponse
from negmt.logio import replace_file


def cache_key(**parts: Any) -> str:
    blob = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


class ResponseCache:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Optional[dict]:
        p = self._path(key)
        for attempt in range(3):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None
            except ValueError:  # cut short by a power cut (entries are not fsynced): a miss, and the entry set aside
                try:
                    p.replace(p.with_name(f"{p.name}.{uuid.uuid4().hex}.corrupt"))
                except OSError:
                    pass
                return None
            except OSError:  # held open for a moment by a virus scanner or indexer: try again, then call it a miss
                time.sleep(0.2 * (attempt + 1))
        return None

    def put(self, key: str, value: dict) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{uuid.uuid4().hex}.tmp")  # unique, so concurrent writers never collide
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, p)


class CachedLLM:
    """Wraps any LLM client. The key covers model, prompts, schema, seed and temperature, plus the client's
    other settings if it reports them (served model, sampling, JSON mode, token cap, extra switches), so a changed
    configs/models.yaml never replays replies made under the old settings.

    Because the seed is part of the key, each run (which has its own seed) gets its own
    responses; replaying the same run returns exactly the same negotiation.
    """

    def __init__(self, inner, cache: ResponseCache):
        self.inner = inner
        self.cache = cache
        self.model = inner.model
        self.settings = getattr(inner, "settings", None)
        self.hits = 0
        self.misses = 0

    def generate(self, system, messages, schema, *, seed=None, temperature=None) -> LLMResponse:
        extra = {"settings": self.settings} if self.settings else {}
        key = cache_key(model=self.model, system=system, messages=messages, schema=schema, seed=seed,
                        temperature=temperature, **extra)
        hit = self.cache.get(key)
        if hit is not None:
            self.hits += 1
            return LLMResponse(**{**hit, "meta": {**hit.get("meta", {}), "cached": True}})
        self.misses += 1
        resp = self.inner.generate(system, messages, schema, seed=seed, temperature=temperature)
        self.cache.put(key, {"text": resp.text, "model": resp.model, "input_tokens": resp.input_tokens,
                             "output_tokens": resp.output_tokens, "usd": resp.usd, "ms": resp.ms, "meta": resp.meta})
        return resp
