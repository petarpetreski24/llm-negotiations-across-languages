"""Quick look at a folder of run logs: one line per negotiation, then totals.

    python -m negmt.summary logs/smoke-local

Shows the outcome, utilities, retries, how often the receiver misread an offer, the
language each agent wrote in, and the translations whose numbers changed. The real
analysis lives in analysis/; this is for checking that a run went as expected.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from negmt.logio import read_run


def summarize(log_dir: str | Path) -> list[dict]:
    rows = []
    for path in sorted(Path(log_dir).glob("*.jsonl")):
        spec, turns, out = read_run(path)
        comp = [t.comprehension for t in turns if t.comprehension]
        flagged = [t.channel for t in turns
                   if t.channel and t.channel.mode != "none" and (t.channel.numbers_missing or t.channel.numbers_extra)]
        rows.append({
            "run": spec["run_id"],
            "status": out.status,
            "turns": out.turns,
            "utility": out.utility,
            "retries": sum(t.retries for t in turns),
            "misread": sum(c["wrong"] for c in comp),
            "read": sum(c["correct"] + c["wrong"] + c["missing"] for c in comp),
            "languages": {t.speaker: t.lang_detected for t in turns},
            "number_flags": [(c.numbers_missing, c.numbers_extra) for c in flagged],
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows = summarize(argv[0])
    for r in rows:
        print(f"{r['run']}: {r['status']}, {r['turns']} turns, utility {r['utility']}, retries {r['retries']}, "
              f"misread {r['misread']}/{r['read']}, languages {r['languages']}, number flags {r['number_flags']}")
    statuses = Counter(r["status"] for r in rows)
    print(f"{len(rows)} runs: {dict(statuses)}; retries {sum(r['retries'] for r in rows)}; "
          f"misread {sum(r['misread'] for r in rows)}/{sum(r['read'] for r in rows)} issues; "
          f"translations with changed numbers {sum(len(r['number_flags']) for r in rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
