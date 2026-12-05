"""Back-translate every machine-translated message, with a different system than the forward one.

    python -m negmt.backtranslate analysis/out/main/tables/messages.csv --out analysis/out/main/backtranslation.csv
        [--system mistral-small-mt] [--alt nllb-200-600m] [--concurrency 8] [--cometkiwi] [--include-roundtrip]

Input: the messages table from `python -m negmt.analysis`. For each message translated src -> tgt
(delivered_text), it translates delivered_text back tgt -> src with --system, or with --alt when
the forward system IS --system (PLAN.md §8: back-translation never uses the forward system).
Adds chrF(source, back-translation) and the number-and-unit check between source and
back-translation; with --cometkiwi also a quality estimate of the forward translation.
Results are appended to OUT.jsonl as they arrive, so an interrupted job resumes where it stopped;
OUT (CSV) is written at the end. Round-trip control cells (C1/C2) are skipped unless
--include-roundtrip: they are scored automatically from their pivot text instead.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from negmt import textcheck

ROOT = Path(__file__).resolve().parents[2]


def back_system(forward: str, system: str, alt: str) -> str:
    return alt if forward == system else system


def run(messages: pd.DataFrame, translators: dict, system: str, alt: str, out_jsonl: Path,
        concurrency: int = 8, progress=print) -> pd.DataFrame:
    done: dict[tuple[str, int], dict] = {}
    if out_jsonl.exists():
        for line in out_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[(r["run_id"], int(r["turn"]))] = r
    todo = [m for m in messages.to_dict("records") if (m["run_id"], int(m["turn"])) not in done]
    progress(f"{len(messages)} messages, {len(done)} already back-translated, {len(todo)} to go")
    lock = threading.Lock()
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)

    def one(m: dict) -> dict:
        name = back_system(m["system"], system, alt)
        res = translators[name].translate(m["delivered_text"], m["tgt"], m["src"])
        missing, extra = textcheck.compare_quantities(m["source_text"], m["src"], res.text, m["src"])
        return {"run_id": m["run_id"], "turn": int(m["turn"]), "cell_base": m["cell_base"], "forward_system": m["system"],
                "bt_system": name, "src": m["src"], "tgt": m["tgt"], "source_text": m["source_text"],
                "delivered_text": m["delivered_text"], "back_text": res.text,
                "chrf": round(textcheck.chrf(res.text, m["source_text"]), 2),
                "bt_numbers_missing": "; ".join(missing), "bt_numbers_extra": "; ".join(extra), "bt_ms": round(res.ms)}

    with out_jsonl.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(one, m) for m in todo]
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            with lock:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                done[(r["run_id"], r["turn"])] = r
            if i % 100 == 0 or i == len(todo):
                progress(f"  {i}/{len(todo)}")
    return pd.DataFrame(list(done.values())).sort_values(["run_id", "turn"]).reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m negmt.backtranslate", description=__doc__.splitlines()[0])
    p.add_argument("messages")
    p.add_argument("--out", required=True)
    p.add_argument("--system", default="mistral-small-mt")
    p.add_argument("--alt", default="nllb-200-600m")
    p.add_argument("--concurrency", type=int, default=8)  # FINKI key: 10 parallel
    p.add_argument("--models", default=str(ROOT / "configs" / "models.yaml"))
    p.add_argument("--cometkiwi", action="store_true", help="add a CometKiwi score for each forward translation")
    p.add_argument("--include-roundtrip", action="store_true")
    p.add_argument("--limit", type=int, help="only the first N messages (trial runs)")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    import yaml

    from negmt.runner import _clients_from_config, load_env_file

    load_env_file(ROOT / ".env")
    messages = pd.read_csv(a.messages)
    if not a.include_roundtrip:
        messages = messages[messages["mode"] == "mt"]
    if a.limit:
        messages = messages.head(a.limit)
    cfg = yaml.safe_load(Path(a.models).read_text(encoding="utf-8"))
    _, make = _clients_from_config(cfg)
    needed = {back_system(s, a.system, a.alt) for s in messages["system"].unique()}
    translators = {name: make(name) for name in needed}
    out = Path(a.out)
    result = run(messages, translators, a.system, a.alt, out.with_suffix(".jsonl"), a.concurrency)
    if a.cometkiwi and not result.empty:
        from negmt.qe import cometkiwi

        result["cometkiwi"] = cometkiwi(result["source_text"].tolist(), result["delivered_text"].tolist())
    result.to_csv(out, index=False, encoding="utf-8")
    print(f"{len(result)} back-translations -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
