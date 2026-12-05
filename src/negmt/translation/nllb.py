"""Client for the NLLB translation service (infra/mt_service.py).

The service is the same on the laptop (nllb-200-distilled-600M, CPU) and on FINKI
(nllb-200-3.3B, GPU); only the model it loads differs, and it reports that model back.
"""

from __future__ import annotations

import time
from typing import Optional

import httpx

from negmt.translation.base import TranslationResult


class NLLBServiceTranslator:
    def __init__(self, base_url: str, name: str = "nllb", *, timeout: float = 120.0, max_retries: int = 3,
                 backoff: float = 2.0, transport: Optional[httpx.BaseTransport] = None):
        self.base_url = base_url.rstrip("/")
        self.name = name
        self.max_retries = max_retries
        self.backoff = backoff
        self._http = httpx.Client(timeout=timeout, transport=transport)

    def health(self) -> dict:
        r = self._http.get(f"{self.base_url}/health")
        r.raise_for_status()
        return r.json()

    def translate(self, text: str, src: str, tgt: str) -> TranslationResult:
        t0 = time.perf_counter()
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                r = self._http.post(f"{self.base_url}/translate", json={"text": text, "src": src, "tgt": tgt})
                if r.status_code >= 500:
                    raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                r.raise_for_status()
                data = r.json()
                return TranslationResult(text=data["text"], system=self.name, ms=(time.perf_counter() - t0) * 1000,
                                         meta={"model": data.get("model"), "sentences": data.get("sentences"),
                                               "preprocess": data.get("preprocess")})
            except (httpx.TransportError, httpx.HTTPStatusError) as err:
                if isinstance(err, httpx.HTTPStatusError) and err.response.status_code < 500:
                    raise
                last = err
                if attempt < self.max_retries:
                    time.sleep(self.backoff * (2**attempt))
        raise RuntimeError(f"{self.name}: translation service failed: {last}")
