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
