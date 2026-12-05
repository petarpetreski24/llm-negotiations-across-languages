"""NLLB-200 translation service: a small HTTP server around a Hugging Face NLLB model.

    python infra/mt_service.py --model facebook/nllb-200-distilled-600M --port 8003            # laptop, CPU
    python infra/mt_service.py --model facebook/nllb-200-3.3B --port 8003 --device cuda       # FINKI GPU

POST /translate {"text": "...", "src": "en", "tgt": "ru"} -> {"text", "model", "sentences", "preprocess", "ms"}
GET  /health -> {"ok": true, "model": "...", "preprocess": "..."}

NLLB is trained on single sentences, so each message is split into sentences, translated in
one batch, and joined again. Paragraph breaks are kept. Each sentence is first cleaned the way
NLLB's training data was (`preprocess`). Standard library server only; needs torch,
transformers and sacremoses (the `localmt` extra). One request is translated at a time.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODES = {"en": "eng_Latn", "ru": "rus_Cyrl"}
# split after . ! ? … when followed by space and an upper-case letter, digit or opening quote
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[\"«“(]?[A-ZА-ЯЁ0-9])")


# a list marker at the start of a line ("1.", "2)", "-", "•"): kept as is, never sent to the model on its own
_MARKER = re.compile(r"^\s*(?:\d{1,2}[.)]|[-•*–])\s+")


def split_sentences(paragraph: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(paragraph.strip()) if s]


def segment(text: str) -> list[tuple[str, list[str]]]:
    """Each line as (its list marker or "", its sentences). Without this, "1. The reservoir..." is split after
    "1." and NLLB translates the bare "1." into words ("What is it?"), as the 4 Dec smoke run showed."""
    out = []
    for line in text.split("\n"):
        m = _MARKER.match(line)
        out.append((m.group(0).strip() + " " if m else "", split_sentences(line[m.end():] if m else line)))
    return out


def rebuild(segments: list[tuple[str, list[str]]], translated: list[str]) -> str:
    done = iter(translated)
    return "\n".join(marker + " ".join(next(done) for _ in sents) if sents else marker.rstrip()
                     for marker, sents in segments)


# Reported by /health and with every translation, so the logs show which input cleaning was used.
PREPROCESS = "stopes: moses punctuation (en), non-printing to space, NFKC"


@functools.lru_cache(maxsize=1)
def _moses():
    from sacremoses import MosesPunctNormalizer

    mpn = MosesPunctNormalizer(lang="en")
    mpn.substitutions = [(re.compile(r), sub) for r, sub in mpn.substitutions]
    return mpn


def preprocess(sentence: str) -> str:
    """Clean a sentence the way NLLB's training data was cleaned (Meta's Stopes pipeline, also used by the public
    NLLB demos): Moses punctuation normalization, non-printing characters to spaces, NFKC.
    Without it NLLB drops «quoted» Russian phrases: in smoke-finki-api4 (5 Dec) it left out the quoted communique
    wording in 7 of 15 such sentences ("Формулировка «принимает к сведению» не пройдет наш парламент" became
    "The wording will not pass our parliament"); with straight quotes it kept all 15."""
    s = _moses().normalize(sentence)
    s = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in s)
    return unicodedata.normalize("NFKC", s)


def prepare(text: str) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """A message's segments, and its sentences as the model receives them."""
    segments = segment(text)
    return segments, [preprocess(s) for _, sents in segments for s in sents]


class NLLB:
    def __init__(self, model_name: str, device: str = "cpu", max_new_tokens: int = 256, num_beams: int = 4):
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        self.torch = torch
        self.model_name = model_name
        self.device = device
        self.max_new_tokens = max_new_tokens
        self.num_beams = num_beams
        self.tok = AutoTokenizer.from_pretrained(model_name)
        dtype = torch.float16 if device.startswith("cuda") else torch.float32
        self.model = AutoModelForSeq2SeqLM.from_pretrained(model_name, torch_dtype=dtype).to(device).eval()
        self.lock = threading.Lock()

    def translate(self, text: str, src: str, tgt: str) -> tuple[str, int]:
        segments, sentences = prepare(text)
        if not sentences:
            return text, 0
        with self.lock, self.torch.inference_mode():
            self.tok.src_lang = CODES[src]
            enc = self.tok(sentences, return_tensors="pt", padding=True, truncation=True, max_length=512).to(self.device)
            out = self.model.generate(**enc, forced_bos_token_id=self.tok.convert_tokens_to_ids(CODES[tgt]),
                                      num_beams=self.num_beams, max_new_tokens=self.max_new_tokens)
            translated = self.tok.batch_decode(out, skip_special_tokens=True)
        return rebuild(segments, translated), len(sentences)


class NLLBCT2(NLLB):
    """The same model converted to CTranslate2 (int8 on CPU): ~3-4x faster on a laptop, same splitting and beam size.

    Convert once:  ct2-transformers-converter --model <hf folder> --output_dir <ct2 folder> --quantization int8
    """

    def __init__(self, model_dir: str, tokenizer: str, device: str = "cpu", max_new_tokens: int = 256,
                 num_beams: int = 4, compute_type: str = "int8", threads: int = 0):
        import ctranslate2
        from transformers import AutoTokenizer

        self.model_name = model_dir
        self.max_new_tokens = max_new_tokens
        self.num_beams = num_beams
        self.tok = AutoTokenizer.from_pretrained(tokenizer)
        self.model = ctranslate2.Translator(model_dir, device=device, compute_type=compute_type, intra_threads=threads)
        self.lock = threading.Lock()

    def translate(self, text: str, src: str, tgt: str) -> tuple[str, int]:
        segments, sentences = prepare(text)
        if not sentences:
            return text, 0
        with self.lock:
            self.tok.src_lang = CODES[src]
            tokens = [self.tok.convert_ids_to_tokens(self.tok.encode(s, truncation=True, max_length=512)) for s in sentences]
            res = self.model.translate_batch(tokens, target_prefix=[[CODES[tgt]]] * len(tokens), beam_size=self.num_beams,
                                             max_decoding_length=self.max_new_tokens)
            translated = [self.tok.decode(self.tok.convert_tokens_to_ids(r.hypotheses[0][1:]), skip_special_tokens=True)
                          for r in res]
        return rebuild(segments, translated), len(sentences)


def make_handler(engine: NLLB):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"ok": True, "model": engine.model_name, "preprocess": PREPROCESS})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/translate":
                return self._send(404, {"error": "not found"})
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                src, tgt, text = req["src"], req["tgt"], req["text"]
                if src not in CODES or tgt not in CODES:
                    return self._send(400, {"error": f"languages must be in {sorted(CODES)}"})
            except (ValueError, KeyError) as err:
                return self._send(400, {"error": f"bad request: {err}"})
            t0 = time.perf_counter()
            try:
                out, n = engine.translate(text, src, tgt)
            except Exception as err:  # report, keep serving
                return self._send(500, {"error": f"{type(err).__name__}: {err}"})
            self._send(200, {"text": out, "model": engine.model_name, "sentences": n, "preprocess": PREPROCESS,
                             "ms": round((time.perf_counter() - t0) * 1000, 1)})

        def log_message(self, fmt, *args):  # quiet: one line per request is enough
            print(f"{self.address_string()} {fmt % args}", flush=True)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="facebook/nllb-200-distilled-600M")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8003)
    ap.add_argument("--ct2", metavar="DIR", help="use this CTranslate2 conversion of --model (tokenizer from --model)")
    ap.add_argument("--threads", type=int, default=0, help="CTranslate2 CPU threads (0 = default)")
    args = ap.parse_args()
    engine = NLLBCT2(args.ct2, args.model, args.device, threads=args.threads) if args.ct2 else NLLB(args.model, args.device)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(engine))
    print(f"NLLB service ready on http://{args.host}:{args.port} with {args.model}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
