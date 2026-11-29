# Running the pipeline on the laptop

The code never talks to a model directly. It talks to *endpoints* named in [configs/models.yaml](../../configs/models.yaml):
- negotiators and LLM translators: any OpenAI-compatible chat server;
- NLLB: the small HTTP service in [infra/mt_service.py](../mt_service.py);
- retrieval: an embedder that runs inside the runner.

So the same experiment runs in three places, and only names and URLs change:

| Where | Negotiator | MT1 | MT2 | Embedder | Experiment |
|---|---|---|---|---|---|
| Laptop (free, CPU) | `local-small`: Qwen3-4B-Instruct (GGUF) on llama.cpp's `llama-server` | `nllb-200-600m` (distilled NLLB) | `local-small-mt`: the same small model with the Hy-MT prompt | `bge-m3-local` | `smoke-local.yaml` (7 runs) or `smoke-local-llm.yaml` (5 runs, chat model only) |
| Hosted API (optional, dev only) | `remote-dev`: any OpenAI-compatible provider, set in `.env` | as above | as above | `bge-m3` | copy `smoke-local.yaml`, set `model: remote-dev` |
| FINKI (the study) | `qwen3.8-27b`, `gemma-4-31b` on vLLM | `nllb-200-3.3b` | `hy-mt2-7b` | `bge-m3` | `smoke-finki.yaml`, `pilot.yaml`, `aa-test.yaml`, `main.yaml` |

The laptop stand-ins test the plumbing only. Their results are not part of the study.

## What the laptop runs showed (28 Nov)

12 negotiations (`smoke-local-llm` + `smoke-local`), every channel type:
- 0 crashes, 0 invalid replies (the server enforces the JSON schema), every message and plan in the right language, 0 mentions of translation;
- 15–29 minutes per negotiation: about 2–3 minutes per reply (1,500–6,000 prompt tokens) and 30–50 seconds per translation, because the chat model, NLLB and BGE-M3 share the CPU;
- what they changed in the code: the number-and-unit check, no repeated briefing sections, one progress line per run, `python -m negmt.summary`, and the token and memory figures in [planning/compute_model.py](../../planning/compute_model.py).

```powershell
.venv\Scripts\python.exe -m negmt.summary logs\smoke-local
```

## One-time setup (already done on this laptop, 28 Nov)

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev,review]"
```

```powershell
.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```

```powershell
.venv\Scripts\python.exe -m pip install -e ".[localmt]" sentence-transformers
```

**Chat server:** llama.cpp's official CPU build (release b12831 from github.com/ggml-org/llama.cpp, `llama-b12831-bin-win-cpu-x64.zip`, unpacked into `models/llama.cpp-b12831/`). It picks the right code for the CPU at start-up. The `llama-cpp-python` wheel was tried first, but its prebuilt binary crashes on this CPU ("illegal instruction"). Ollama would also work (`ollama-small` in `models.yaml`).

**Model files** (~7 GB; `models/` is not committed):
- `models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf` (from `unsloth/Qwen3-4B-Instruct-2507-GGUF`);
- `models/nllb-200-distilled-600M/` and `models/bge-m3/` (from `facebook/nllb-200-distilled-600M` and `BAAI/bge-m3`).

They were fetched with resumable `curl`, because the Hugging Face client kept stalling on this connection. For a fresh machine, [infra/models-laptop.txt](../models-laptop.txt) lists the same files at pinned revisions, plus Tencent's Hy-MT2 GGUF builds. [infra/fetch_models.sh](../fetch_models.sh) puts each repo in `models/<owner>/<repo>/`, so adjust the paths below to match.

```powershell
bash infra/fetch_models.sh infra/models-laptop.txt models
```

## Each session: start two servers, each in its own terminal

```powershell
models\llama.cpp-b12831\llama-server.exe -m models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf --alias local-small --host 127.0.0.1 --port 8080 -c 24576 --parallel 2 -t 8 --jinja
```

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

Logs go to `logs/smoke-local/`; delete that folder to run the same negotiations again (replies are cached in `cache/`, so delete that too for fresh replies). The chat server holds about 7 GB of RAM while it runs; close its terminal when done.

## Testing the real MT2 family before FINKI

Tencent publishes GGUF builds of Hy-MT2 (1.8B: 1.9 GB, Q8_0; 7B: 4.6 GB, Q4_K_M), listed in `infra/models-laptop.txt`. The 7B file is in `models/tencent/Hy-MT2-7B-GGUF/` (downloaded 29 Nov). Its model card says the GGUFs depend on a llama.cpp kernel that is not merged yet (PR #22836), so the official build may refuse to load it; if so, Hy-MT2 is first tested on FINKI.

Start it in a third terminal (it needs about 6 GB of RAM next to the chat server):

```powershell
models\llama.cpp-b12831\llama-server.exe -m models\tencent\Hy-MT2-7B-GGUF\Hy-MT2-7B-Q4_K_M.gguf --alias hy-mt2-7b-gguf --host 127.0.0.1 --port 8081 -c 8192 --parallel 2 -t 8 --jinja
```

*Done 29 Nov:* it loaded and ran with the card's prompt; results in CHECKLIST.md §7.

Then compare it with the stand-ins on the smoke messages and the statement formulas (`hy-mt2-7b-gguf` in `models.yaml` uses the card's prompt and sampling):

```powershell
.venv\Scripts\python.exe -m negmt.mtcompare logs\smoke-local --systems hy-mt2-7b-gguf nllb-200-600m local-small-mt --n 10 --out analysis\out\g8-laptop
```

## Switching to stronger models later

- **FINKI:** start the vLLM servers and the NLLB service with [infra/slurm/serve_models.sbatch](../slurm/serve_models.sbatch); the runner reads the `*_BASE_URL` variables from the job (or `.env` through an SSH tunnel). Start with `smoke-finki.yaml`.
- **Hosted API:** set `REMOTE_BASE_URL`, `REMOTE_MODEL` and `REMOTE_API_KEY` in `.env` and use `model: remote-dev`. This sends the prompts to an outside service, so use it for quick tests only, not for the study's results.

## CometKiwi on the laptop (done 29 Nov)

`unbabel-comet` pins older numpy and pandas, so it lives in its own environment:

```powershell
python -m venv .venv-qe
```

```powershell
.venv-qe\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```

```powershell
.venv-qe\Scripts\python.exe -m pip install unbabel-comet
```

The checkpoint (licence accepted on Hugging Face) and its encoder's tokenizer come from `infra/models-finki.txt` (`Unbabel/wmt22-cometkiwi-da`, `microsoft/infoxlm-large`). With `QE_PYTHON`, `COMETKIWI_PATH` and `COMETKIWI_ENCODER` set (see `.env.example`), `--cometkiwi` in `negmt.mtcompare` and `negmt.backtranslate` scores in that environment.
