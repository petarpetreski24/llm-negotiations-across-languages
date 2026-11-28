"""python -m negmt.analysis LOG_DIR [LOG_DIR ...] --out DIR [--labels LABELS.csv] [--no-figures]

Reads run logs (one or more folders), writes DIR/tables/*.csv, DIR/*.csv, DIR/report.md and
DIR/figures/*.pdf|png. LABELS.csv (optional) holds error labels per translated message, with
columns run_id, turn, category (from the judge or the reviewer); see report.error_links.
Needs the `analysis` extra.
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from negmt.analysis import report, tables


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m negmt.analysis", description=__doc__.splitlines()[0])
    p.add_argument("logs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--labels")
    p.add_argument("--no-figures", action="store_true")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    t = tables.load(a.logs)
    if t.runs.empty:
        print("no run logs found")
        return 1
    labels = pd.read_csv(a.labels) if a.labels else None
    path = report.write(t, a.out, labels=labels, figures=not a.no_figures)
    print(f"{len(t.runs)} runs -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
