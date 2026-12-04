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
| FINKI's hosted models (the study since 4 Dec) | `qwen3.8-flash-next`, `gemma4-26b-a4b` through FINKI's LiteLLM | `nllb-200-600m` (CTranslate2 int8, laptop) | `mistral-small-mt` | `bge-m3-local` | `smoke-finki-api*.yaml`, `pilot.yaml`, `aa-test.yaml`, `main.yaml` |
| FINKI GPUs (the v4 plan) | `qwen3.8-27b`, `gemma-4-31b` on vLLM | `nllb-200-3.3b` | `hy-mt2-7b` | `bge-m3` | `smoke-finki.yaml` (and the study configs with the GPU names) |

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

## FINKI's hosted models from this laptop (since 4 Dec 2026)

FINKI gave us a LiteLLM key for three models on `vllm.finki.ukim.mk`: `qwen3.8-flash-next`, `gemma4-26b-a4b`, `mistral-small-3.2-24b`. Put `FINKI_LLM_BASE_URL` and `FINKI_LLM_API_KEY` in `.env` (template in `.env.example`). The negotiators and Mistral (MT2, as a translator) run there; NLLB, BGE-M3 and CometKiwi run on this laptop.

What the probes on 4 Dec showed:
- **Key limits:** 10 parallel requests, 100 requests per minute, **100,000 tokens per minute** (prompt plus output, all three models together). Tokens per minute is the binding limit: one negotiation is ~110,000 tokens, so about one negotiation per minute. The client waits out HTTP 429 instead of failing.
- **Thinking:** Qwen and Gemma think by default; `chat_template_kwargs: {enable_thinking: false}` passes through LiteLLM and turns it off. Mistral has no thinking mode and rejects that parameter.
- **Structured output:** the JSON schema is enforced for all three (checked with an enum the model could not otherwise satisfy). Gemma, however, loops on whitespace inside the grammar (4–6 of 6 replies ran to the token cap), so it uses `schema_style: json_mode`; plain JSON mode gave 8/8 valid replies, and the runner validates every reply anyway.
- **Speed:** Qwen ~10–25 s per reply, Gemma ~8–10 s, Mistral ~3 s per message translation with 4 in parallel.

**NLLB on this CPU:** the PyTorch service takes ~19 s per 82-word message. Converted to CTranslate2 int8 it takes ~8 s, with the same splitting and beam size (outputs differ only in wording; checked on 4 messages). Convert once, then serve:

```powershell
.venv\Scripts\ct2-transformers-converter.exe --model models\nllb-200-distilled-600M --output_dir models\nllb-200-distilled-600M-ct2-int8 --quantization int8
```

```powershell
.venv\Scripts\python.exe infra\mt_service.py --model models\nllb-200-distilled-600M --ct2 models\nllb-200-distilled-600M-ct2-int8 --port 8003
```

First real run: `configs/experiments/smoke-finki-api.yaml` (4 Dec, 12 runs: A2, B2, B3 with role swaps, C1; both negotiators):
- 0 crashes, 11 deals and 1 timeout; 97.7% of replies valid at the first try (4 retries in 171 replies); every message and plan in the right language; 0 mentions of translation.
- ~67,000 tokens per negotiation (62k prompt, 5k output), 5.8 minutes each, 12 runs in 13 minutes with 8 at once.
- 67 of 142 translated messages changed a number or unit (mostly NLLB-600M): read these before the pilot.
- Estimate at the key's limit: ~1.5 negotiations per minute, so the main grid (1,920 runs) takes ~22–30 h and the pilot ~4–5 h.

What the first run exposed, and the fixes (same 12 runs repeated as `smoke-finki-api2` and `-api3`):

| | run 1 | run 2: plan first, units spelled out, NLLB list fix | run 3: + soft checks |
|---|---|---|---|
| outcomes | 11 deals, 1 timeout | 10 deals, 1 illusory, 1 walk-away | 11 deals, 1 walk-away |
| deals below a side's walk-away value | 2 (the plan, written after the decision, noticed it) | 0 | 0 |
| translations changing a number or unit | 67/142 (NLLB: "bcm" → "billion centimetres") | 21/128 | 10/125 |
| near-verbatim repeat of own last message (similarity ≥ 0.9) | 0 | 4 (one agent sent the same message 5 times) | 0 |
| understood offers: correct / wrong / missing | 93% / 1% / 6% | 89% / 4% / 7% | 93% / 1% / 6% |
| replies valid at the first try | 97.7% | 100% | 96.3% (7 soft-check retries) |

The illusory agreement in run 2 was not a translation error: the sender's message named monitoring option 3 while its own JSON offer said option 2. The judge's offer extraction is what separates such sender inconsistencies from translation errors.

Fourth run after the pre-pilot fixes, `smoke-finki-api4` (5 Dec; the pilot's six cells, Hawk-Dove, both negotiators, 18 runs, 15 minutes): 0 crashes, 0 errors; 14 deals and 4 walk-aways, 3 of them leaving an offer better than walking away (persona-driven refusals over the treaty wording, and one miscounted score); first-try validity 97.9% (Gemma) and 100% (Qwen), with 10 soft-check retries for repeated messages (2 left after the last attempt); every message and plan in the right language; 2 matches for "translation" were "interpreted" in another sense; 18 of 116 translations changed a number or unit, almost all NLLB-600M with Qwen's "BCM" (copied, or rendered as "billion dollars"); no translation hit the token cap; ~58,000 tokens per negotiation, projecting the main grid at ~25 hours.

## Running the pilot (ready 4 Dec, not started)

Start the NLLB service (above), keep the laptop plugged in and awake, then:

```powershell
.venv\Scripts\python.exe -m negmt.runner configs\experiments\pilot.yaml --check
```

```powershell
.venv\Scripts\python.exe -m negmt.runner configs\experiments\pilot.yaml
```

```powershell
.venv\Scripts\python.exe -m negmt.runner configs\experiments\aa-test.yaml
```

```powershell
.venv\Scripts\python.exe -m negmt.summary logs\pilot --aa logs\aa-test
```

- Runs go repetition by repetition (every cell, pairing and model, then the next repetition), so stopping early leaves a balanced sample; a restart skips every finished run.
- The summary prints the totals per negotiator and gates G1–G7 and G9. G8: `python -m negmt.mtcompare logs\pilot --systems mistral-small-mt nllb-200-600m --cometkiwi --out analysis\out\g8`.
- After the pilot, copy `logs\` and `cache\` somewhere safe: they are not in git.

What the pre-pilot check on 4 Dec found and fixed:
- G1 would have counted soft-check retries as format failures (Qwen was at exactly 95.0% in run 3 because of them): every turn now logs why each attempt was rejected.
- The judge, with Gemma in JSON mode, answered with its own field names and the label tables crashed: the judge now states its schema in the prompt and rejects replies that do not follow it (4 of 4 messages labelled, 6 of 6 offers extracted afterwards).
- An LLM translation cut off by the token cap would have been delivered silently: it is now flagged (the cap for Mistral is 2,048 tokens, ~5x the longest message), and an empty translation fails the run so it is redone.
- The cache key did not include sampling or JSON-mode settings: it does now.
- Misreads: 86% of them are nulls ("not made clear in the latest message", which the prompt allows); about 1% of all readings are wrong values. The summary shows both.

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
