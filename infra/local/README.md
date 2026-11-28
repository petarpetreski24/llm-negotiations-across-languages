# Running the pipeline on the laptop

The code never talks to a model directly. It talks to *endpoints* named in [configs/models.yaml](../../configs/models.yaml):
- negotiators and LLM translators: any OpenAI-compatible chat server;
- NLLB: the small HTTP service in [infra/mt_service.py](../mt_service.py);
- retrieval: an embedder that runs inside the runner.

So the same experiment runs in three places, and only names and URLs change:

| Where | Negotiator | MT1 | MT2 | Embedder | Experiment |
|---|---|---|---|---|---|
| Laptop (free, CPU) | `local-small`: Qwen3-4B-Instruct (GGUF) on a llama.cpp server | `nllb-200-600m` (distilled NLLB) | `local-small-mt`: the same small model with the Hy-MT prompt | `bge-m3` | `smoke-local.yaml` |
| Hosted API (optional, dev only) | `remote-dev`: any OpenAI-compatible provider, set in `.env` | as above | as above | `bge-m3` | copy `smoke-local.yaml`, set `model: remote-dev` |
| FINKI (the study) | `qwen3.8-27b`, `gemma-4-31b` on vLLM | `nllb-200-3.3b` | `hy-mt2-7b` | `bge-m3` | `pilot.yaml`, `main.yaml` |

The laptop stand-ins test the plumbing only. Their results are not part of the study.

## One-time setup (already done on this laptop, 28 Nov)

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev,review]"
.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python.exe -m pip install -e ".[localmt]"
.venv\Scripts\python.exe -m pip install "llama-cpp-python[server]" --only-binary=:all: --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
```

Model files (~7 GB; `models/` is not committed):
- `models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf` from `unsloth/Qwen3-4B-Instruct-2507-GGUF`;
- `facebook/nllb-200-distilled-600M` and `BAAI/bge-m3`, in the Hugging Face cache (downloaded on first use).

## Each session: start two servers, each in its own terminal

```powershell
.venv\Scripts\python.exe -m llama_cpp.server --model models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf --model_alias local-small --port 8080 --n_ctx 16384 --n_threads 8
```

```powershell
.venv\Scripts\python.exe infra\mt_service.py --model facebook/nllb-200-distilled-600M --port 8003
```

Then check and run:

```powershell
.venv\Scripts\python.exe -m negmt.runner configs\experiments\smoke-local.yaml --check
```

```powershell
.venv\Scripts\python.exe -m negmt.runner configs\experiments\smoke-local.yaml
```

The llama.cpp server enforces the reply's JSON schema with a grammar, as vLLM does on FINKI. On this CPU, one negotiation takes a few minutes. Logs go to `logs/smoke-local/`; delete that folder to run again.

## Switching to stronger models later

- **FINKI:** start the vLLM servers and the NLLB service with [infra/slurm/serve_models.sbatch](../slurm/serve_models.sbatch); the runner reads the `*_BASE_URL` variables from the job (or `.env` through an SSH tunnel). Use `pilot.yaml`.
- **Hosted API:** set `REMOTE_BASE_URL`, `REMOTE_MODEL` and `REMOTE_API_KEY` in `.env` and use `model: remote-dev`. This sends the prompts to an outside service, so use it for quick tests only, not for the study's results.
