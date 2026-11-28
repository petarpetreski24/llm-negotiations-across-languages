"""LLM-based translation through any OpenAI-compatible server.

Used for MT2 (Hy-MT2-7B on FINKI) and, for local smoke runs, any small chat model as a
stand-in. The prompt follows the Hunyuan-MT model-card format for non-Chinese pairs
("Translate the following segment into <language>, without additional explanation.");
whether Hy-MT2 keeps exactly this format is checked in the pilot.
The translation prompt is separate from the agents' prompts: agents never see it.
"""

from __future__ import annotations

import re

from negmt.llm.openai_compat import OpenAICompatClient
from negmt.translation.base import TranslationResult

LANGUAGE_NAMES = {"en": "English", "ru": "Russian"}
PROMPT = "Translate the following segment into {language}, without additional explanation.\n\n{text}"
_QUOTES = re.compile(r'^\s*(["«“])(.*)(["»”])\s*$', re.S)


def clean_output(text: str) -> str:
    """Drop wrapping quotes and a leading 'Translation:' label that chat models sometimes add."""
    text = re.sub(r"^\s*(translation|перевод)\s*:\s*", "", text.strip(), flags=re.I)
    m = _QUOTES.match(text)
    return m.group(2).strip() if m else text


class OpenAIMTTranslator:
    def __init__(self, client: OpenAICompatClient, name: str, temperature: float | None = None):
        self.client = client
        self.name = name
        self.temperature = temperature

    def translate(self, text: str, src: str, tgt: str) -> TranslationResult:
        prompt = PROMPT.format(language=LANGUAGE_NAMES[tgt], text=text)
        out, usage, ms = self.client.chat([{"role": "user", "content": prompt}], temperature=self.temperature)
        return TranslationResult(text=clean_output(out), system=self.name, ms=ms,
                                 meta={"model": self.client.served_name, "tokens": usage})
