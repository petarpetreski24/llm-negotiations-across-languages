"""JSONL run logs: one file per negotiation (spec line, one line per turn, outcome line)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel

from negmt.schemas import Outcome, RunSpec, TurnRecord


def log_path(root: str | Path, run_id: str) -> Path:
    return Path(root) / (run_id.replace("/", "__") + ".jsonl")


def write_run(path: str | Path, spec: RunSpec, turns: Iterable[TurnRecord], outcome: Outcome, meta: dict | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        head = {"type": "spec", **spec.model_dump(mode="json"), "meta": meta or {}}
        f.write(json.dumps(head, ensure_ascii=False) + "\n")
        for rec in turns:
            f.write(_line(rec))
        f.write(_line(outcome))
        f.flush()
        os.fsync(f.fileno())  # on disk before it counts as logged, so a power cut cannot leave half a log behind
    replace_file(tmp, path)  # atomic: a log file exists only if the run finished
    return path


def replace_file(src: Path, dst: Path, attempts: int = 5) -> None:
    """os.replace, tried again for a moment if Windows refuses because a virus scanner or indexer has dst open."""
    for i in range(attempts):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.2 * (i + 1))


def read_run(path: str | Path) -> tuple[dict, list[TurnRecord], Outcome]:
    lines = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines or lines[0].get("type") != "spec" or lines[-1].get("type") != "outcome":
        raise ValueError(f"{path}: incomplete run log")
    turns = [TurnRecord.model_validate(l) for l in lines[1:-1]]
    return lines[0], turns, Outcome.model_validate(lines[-1])


def is_complete(path: str | Path) -> bool:
    """Whether a log holds a whole run (spec first, outcome last), without validating every turn as read_run does."""
    try:
        lines = [l for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
        first, last = json.loads(lines[0]), json.loads(lines[-1])
        return isinstance(first, dict) and isinstance(last, dict) and first.get("type") == "spec" \
            and last.get("type") == "outcome"
    except (OSError, ValueError, IndexError):  # unreadable, not UTF-8 or JSON (both ValueErrors), or empty
        return False


def _line(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), ensure_ascii=False) + "\n"
