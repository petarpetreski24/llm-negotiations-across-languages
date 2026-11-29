"""CometKiwi quality estimates (Unbabel/wmt22-cometkiwi-da): source + translation -> score, no reference.

Needs `pip install unbabel-comet` (its own environment: it pins older numpy/pandas) and the
checkpoint (licence accepted on Hugging Face). From the main environment, set QE_PYTHON to that
environment's python and the scoring runs there. COMETKIWI_PATH = the downloaded folder's
checkpoints/model.ckpt; the model is about 2.3 GB and runs on one GPU (or slowly on a CPU).

On loading, COMET also fetches the tokenizer and config of the encoder it was built on
(`pretrained_model: microsoft/infoxlm-large` in hparams.yaml) from the Hugging Face Hub. Offline
(FINKI's GPU nodes), set COMETKIWI_ENCODER to a local copy of those files (infra/models-finki.txt):
hparams.yaml is then pointed at that folder before loading.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Sequence

MODEL = "Unbabel/wmt22-cometkiwi-da"


def cometkiwi(sources: Sequence[str], translations: Sequence[str], checkpoint: str | None = None,
              batch_size: int = 32, gpus: int | None = None) -> list[float]:
    try:
        from comet import download_model, load_from_checkpoint
    except ImportError:
        if os.environ.get("QE_PYTHON"):
            return _in_qe_env(sources, translations, batch_size)
        raise

    path = checkpoint or os.environ.get("COMETKIWI_PATH") or download_model(MODEL)
    encoder = os.environ.get("COMETKIWI_ENCODER")
    if encoder:
        use_local_encoder(path, encoder)
    model = load_from_checkpoint(path)
    if gpus is None:
        try:
            import torch

            gpus = 1 if torch.cuda.is_available() else 0
        except ImportError:
            gpus = 0
    data = [{"src": s, "mt": t} for s, t in zip(sources, translations)]
    return [float(x) for x in model.predict(data, batch_size=batch_size, gpus=gpus, progress_bar=False).scores]


def _in_qe_env(sources: Sequence[str], translations: Sequence[str], batch_size: int) -> list[float]:
    """Score in the separate CometKiwi environment ($QE_PYTHON), through a temporary CSV."""
    import subprocess
    import tempfile

    import pandas as pd

    src_dir = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        inp, out = Path(tmp) / "in.csv", Path(tmp) / "out.csv"
        pd.DataFrame({"source_text": list(sources), "delivered_text": list(translations)}).to_csv(inp, index=False)
        env = {**os.environ, "PYTHONPATH": str(src_dir), "PYTHONIOENCODING": "utf-8"}
        subprocess.run([str(Path(os.environ["QE_PYTHON"]).resolve()), "-m", "negmt.qe", str(inp), "--out", str(out),
                        "--batch-size", str(batch_size)], check=True, env=env)
        return pd.read_csv(out)["cometkiwi"].astype(float).tolist()


def use_local_encoder(checkpoint: str | Path, encoder_dir: str | Path) -> bool:
    """Point the checkpoint's hparams.yaml (one folder above checkpoints/) at a local encoder folder.
    Returns True if the file was changed."""
    hparams = Path(checkpoint).resolve().parent.parent / "hparams.yaml"
    text = hparams.read_text(encoding="utf-8")
    target = Path(encoder_dir).resolve().as_posix()
    new = re.sub(r"(?m)^pretrained_model:.*$", f"pretrained_model: {target}", text)
    if new != text:
        hparams.write_text(new, encoding="utf-8")
    return new != text


def main(argv: list[str] | None = None) -> int:
    """python -m negmt.qe BT.csv --out OUT.csv: add a `cometkiwi` column (source_text -> delivered_text)."""
    import argparse

    import pandas as pd

    p = argparse.ArgumentParser(prog="python -m negmt.qe")
    p.add_argument("table")
    p.add_argument("--out", required=True)
    p.add_argument("--batch-size", type=int, default=32)
    p.add_argument("--src-col", default="source_text")
    p.add_argument("--mt-col", default="delivered_text")
    a = p.parse_args(argv)
    df = pd.read_csv(a.table)
    df["cometkiwi"] = cometkiwi(df[a.src_col].tolist(), df[a.mt_col].tolist(), batch_size=a.batch_size)
    df.to_csv(a.out, index=False, encoding="utf-8")
    print(f"{len(df)} CometKiwi scores -> {a.out}; mean {df['cometkiwi'].mean():.3f}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
