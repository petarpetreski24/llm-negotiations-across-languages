"""LLM-based translation through any OpenAI-compatible server.

Used for MT2 (Hy-MT2-7B on FINKI) and, for local smoke runs, any small chat model as a stand-in.
The prompt is one user message with no system prompt, as the model cards specify:

- "hy-mt2" (default): Hy-MT2's "Default Translation" template, English version (model card,
  checked 29 Nov 2026). The card shows part of it in bold; the bold is markdown emphasis, not
  prompt text, so the asterisks are left out (its own code example has none).
- "hunyuan-mt": the older Hunyuan-MT / Hy-MT1.5 template, kept for comparison.

Language names are written out in English, as the card asks for English-language prompts.
The translation prompt is separate from the agents' prompts: agents never see it.
"""

from __future__ import annotations

import re

from negmt.llm.openai_compat import OpenAICompatClient
from negmt.translation.base import TranslationResult

LANGUAGE_NAMES = {"en": "English", "ru": "Russian"}
PROMPTS = {
    "hy-mt2": ("Translate the following text into {language}. Note that you should only output the translated "
               "result without any additional explanation:\n\n{text}"),
    "hunyuan-mt": "Translate the following segment into {language}, without additional explanation.\n\n{text}",
}
PROMPT = PROMPTS["hy-mt2"]
_QUOTES = re.compile(r'^\s*(["«“])(.*)(["»”])\s*$', re.S)


def clean_output(text: str) -> str:
    """Drop wrapping quotes and a leading 'Translation:' label that chat models sometimes add."""
    text = re.sub(r"^\s*(translation|перевод)\s*:\s*", "", text.strip(), flags=re.I)
    m = _QUOTES.match(text)
    return m.group(2).strip() if m else text


class EmptyTranslation(RuntimeError):
    """The server returned no text: treated as an infrastructure failure (the run is redone), not as MT output."""


class OpenAIMTTranslator:
    def __init__(self, client: OpenAICompatClient, name: str, temperature: float | None = None,
                 prompt_style: str = "hy-mt2"):
        if prompt_style not in PROMPTS:
            raise ValueError(f"unknown prompt_style {prompt_style!r}; one of {sorted(PROMPTS)}")
        self.client = client
        self.name = name
        self.temperature = temperature
        self.prompt = PROMPTS[prompt_style]

    def translate(self, text: str, src: str, tgt: str) -> TranslationResult:
        prompt = self.prompt.format(language=LANGUAGE_NAMES[tgt], text=text)
        out, usage, ms = self.client.chat([{"role": "user", "content": prompt}], temperature=self.temperature)
        result = clean_output(out)
        if not result:
            raise EmptyTranslation(f"{self.name}: empty translation of a {len(text.split())}-word message")
        # A translation stopped by max_tokens is a degenerate output (the cap is several times a message's length):
        # it is delivered as the system produced it and flagged in the channel record, not silently trimmed.
        return TranslationResult(text=result, system=self.name, ms=ms,
                                 meta={"model": self.client.served_name, "tokens": usage,
                                       "truncated": bool(usage.get("truncated"))})
