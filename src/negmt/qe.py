"""CometKiwi quality estimates (Unbabel/wmt22-cometkiwi-da): source + translation -> score, no reference.

Needs `pip install unbabel-comet` and the checkpoint (licence accepted on Hugging Face). On FINKI
set COMETKIWI_PATH to the downloaded folder's checkpoints/model.ckpt; the model is about 2.3 GB
and runs on one GPU (or slowly on a CPU).
"""

from __future__ import annotations

import os
from typing import Sequence

MODEL = "Unbabel/wmt22-cometkiwi-da"


def cometkiwi(sources: Sequence[str], translations: Sequence[str], checkpoint: str | None = None,
              batch_size: int = 32, gpus: int | None = None) -> list[float]:
    from comet import download_model, load_from_checkpoint

    path = checkpoint or os.environ.get("COMETKIWI_PATH") or download_model(MODEL)
    model = load_from_checkpoint(path)
    if gpus is None:
        try:
            import torch

            gpus = 1 if torch.cuda.is_available() else 0
        except ImportError:
            gpus = 0
    data = [{"src": s, "mt": t} for s, t in zip(sources, translations)]
    return [float(x) for x in model.predict(data, batch_size=batch_size, gpus=gpus, progress_bar=False).scores]


def main(argv: list[str] | None = None) -> int:
    """python -m negmt.qe BT.csv --out OUT.csv: add a `cometkiwi` column (source_text -> delivered_text)."""
    import argparse

    import pandas as pd

    p = argparse.ArgumentParser(prog="python -m negmt.qe")
    p.add_argument("table")
    p.add_argument("--out", required=True)
    p.add_argument("--batch-size", type=int, default=32)
    a = p.parse_args(argv)
    df = pd.read_csv(a.table)
    df["cometkiwi"] = cometkiwi(df["source_text"].tolist(), df["delivered_text"].tolist(), batch_size=a.batch_size)
    df.to_csv(a.out, index=False, encoding="utf-8")
    print(f"{len(df)} CometKiwi scores -> {a.out}; mean {df['cometkiwi'].mean():.3f}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
