# Running the pipeline on the laptop

The code never talks to a model directly. It talks to *endpoints* named in [configs/models.yaml](../../configs/models.yaml):
- negotiators and LLM translators: any OpenAI-compatible chat server;
- NLLB: the small HTTP service in [infra/mt_service.py](../mt_service.py);
- retrieval: an embedder that runs inside the runner.

So the same experiment runs in three places, and only names and URLs change:

| Where | Negotiator | MT1 | MT2 | Embedder | Experiment |
|---|---|---|---|---|---|
| Laptop (free, CPU) | `local-small`: Qwen3-4B-Instruct (GGUF) on a llama.cpp server | `nllb-200-600m` (distilled NLLB) | `local-small-mt`: the same small model with the Hy-MT prompt | `bge-m3-local` | `smoke-local.yaml` (or `smoke-local-llm.yaml`: chat model only) |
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
- `models/nllb-200-distilled-600M/` and `models/bge-m3/`: the files of `facebook/nllb-200-distilled-600M` and `BAAI/bge-m3` (pinned revisions), downloaded with resumable `curl -C -` because the Hugging Face client kept stalling on this connection.

## Each session: start two servers, each in its own terminal

```powershell
models\llama.cpp-b12831\llama-server.exe -m models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf --alias local-small --host 127.0.0.1 --port 8080 -c 24576 --parallel 2 -t 8 --jinja
```

`llama-server.exe` is the official CPU build of llama.cpp (release b12831 from github.com/ggml-org/llama.cpp, `llama-b12831-bin-win-cpu-x64.zip`, unpacked into `models/llama.cpp-b12831/`). It picks the right code for the CPU at start-up. The `llama-cpp-python` wheel was tried first, but its prebuilt binary crashes on this laptop's CPU ("illegal instruction"). Ollama would also work (`ollama-small` in `models.yaml`).

```powershell
.venv\Scripts\python.exe infra\mt_service.py --model models\nllb-200-distilled-600M --port 8003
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
