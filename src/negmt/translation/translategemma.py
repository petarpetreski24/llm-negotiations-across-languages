"""TranslateGemma (google/translategemma-27b-it) through an OpenAI-compatible server (vLLM).

Its chat template is strict: one user message whose content is a list with exactly one entry,
{"type": "text", "source_lang_code": "en", "target_lang_code": "ru", "text": ...}, and the
template turns that into the model's own translation instruction (model card, 29 Nov 2026).
Two ways to send that, set by `mode` in configs/models.yaml:

- "rendered" (default when the tokenizer is on disk): render the prompt locally with the
  checkpoint's own chat template (transformers' apply_chat_template) and send it to
  /v1/completions. This does not depend on how the server treats extra content keys.
- "parts": send the structured content to /v1/chat/completions and let the server apply the
  template. Works only if the server passes source_lang_code / target_lang_code through to the
  template (vLLM: check with `--chat-template-content-format openai`); verified on FINKI.

Decoding is greedy, as in the model card. Used for back-translation in the error analysis, and
as MT2 if Hy-MT2 fails pilot gate G8 (PLAN.md §8).
"""

from __future__ import annotations

from typing import Callable, Optional

from negmt.llm.openai_compat import OpenAICompatClient
from negmt.translation.base import TranslationResult
from negmt.translation.openai_mt import clean_output

Renderer = Callable[[list[dict]], str]


def request_messages(text: str, src: str, tgt: str) -> list[dict]:
    return [{"role": "user", "content": [{"type": "text", "source_lang_code": src, "target_lang_code": tgt, "text": text}]}]


def strip_bos(text: str, bos: str | None) -> str:
    """The template starts with <bos>, and the server's tokenizer adds one too: keep only the server's."""
    return text[len(bos):] if bos and text.startswith(bos) else text


def tokenizer_renderer(path: str) -> Renderer:
    """Render requests with the checkpoint's own chat template (needs the `localmt` extra and the tokenizer files).

    Checked 29 Nov with the real tokenizer files: the template turns the request into Google's
    instruction ("You are a professional English (en) to Russian (ru) translator. ... Please
    translate the following English text into Russian:") followed by the text.
    """
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(path)

    def render(messages: list[dict]) -> str:
        return strip_bos(tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True), tok.bos_token)

    return render


class TranslateGemmaTranslator:
    def __init__(self, client: OpenAICompatClient, name: str, mode: str = "rendered",
                 renderer: Optional[Renderer] = None):
        if mode not in ("rendered", "parts"):
            raise ValueError(f"unknown TranslateGemma mode {mode!r}")
        if mode == "rendered" and renderer is None:
            raise ValueError("mode 'rendered' needs a renderer (the checkpoint's tokenizer)")
        self.client, self.name, self.mode, self.renderer = client, name, mode, renderer

    def translate(self, text: str, src: str, tgt: str) -> TranslationResult:
        messages = request_messages(text, src, tgt)
        if self.mode == "rendered":
            out, usage, ms = self.client.complete(self.renderer(messages), temperature=0.0)
        else:
            out, usage, ms = self.client.chat(messages, temperature=0.0)
        return TranslationResult(text=clean_output(out), system=self.name, ms=ms,
                                 meta={"model": self.client.served_name, "tokens": usage, "mode": self.mode})
