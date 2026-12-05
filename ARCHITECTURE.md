# Architecture: what we will build (v3: measured on the laptop, ready for FINKI)

This is the companion to [PLAN.md](PLAN.md), which covers the study design. This file covers the software: components, how they communicate, where they run, what space they use, how they are set up, data formats, the protocol, tests and the build order.

> **The model choices were frozen on 5 Dec 2026** (git tag `v1.0-frozen`), after the pilot gates (PLAN.md §14): FINKI's hosted Qwen and Gemma as negotiators, NLLB-600M and FINKI's Mistral as translators. The software does not depend on them: any model served through an OpenAI-compatible API can be swapped in by editing `configs/models.yaml`.
>
> **v3 (28 Nov):** the whole pipeline ran end to end on the laptop with free stand-in models (12 negotiations). The figures marked *measured* come from those runs, from the real models' tokenizers and configuration files, or from Hugging Face.
>
> **v4 (4 Dec): FINKI's hosted models.** FINKI gave us an API key instead of GPUs, so the study now runs as described in §0 below. The GPU sections that follow (§3–§4 and the SLURM scripts) describe the original plan and stay valid if GPUs become available.

## 0. Since 4 Dec: where everything runs

| Part | Model | Where | How the runner reaches it |
|---|---|---|---|
| Negotiator 1 | `qwen3.8-flash-next` | FINKI, LiteLLM in front of vLLM (`vllm.finki.ukim.mk`) | HTTPS, key in `.env` (`FINKI_LLM_*`) |
| Negotiator 2, error judge | `gemma4-26b-a4b` | same | same; `schema_style: json_mode` (see below) |
| MT2 | `mistral-small-3.2-24b` (`mistral-small-mt`) | same | same; temperature 0, the plain "output only the translation" prompt |
| MT1 | NLLB-200-distilled-600M, CTranslate2 int8 | the laptop's CPU, `infra/mt_service.py --ct2` on :8003 | HTTP on localhost |
| Retrieval | BGE-M3 (`bge-m3-local`) | the laptop's CPU, inside the runner | in-process |
| Quality estimate | CometKiwi | the laptop's CPU, in `.venv-qe` | subprocess |

What the hosted setup changed in the software (all tested):
- **Key limits:** 10 parallel requests, 100 per minute, 100,000 tokens per minute for all three models together. Experiments use `concurrency: 8` (one request in flight per negotiation), and the client waits out HTTP 429 instead of failing.
- **Gemma and JSON:** under the strict schema grammar Gemma loops on whitespace, so it gets plain JSON mode and the field list from the prompt; the agent validates every reply anyway. The judge now states its JSON schema in the prompt and rejects replies that do not follow it.
- **Determinism:** none of the hosted models reproduces a reply from its seed under the load of a run (5 Dec: six identical requests sent in parallel with the same seed gave six different replies, for Qwen and for Gemma; a request sent alone does repeat itself). Replays therefore come from the response cache and the logs, never from re-asking the model. The cache key includes the client's settings (served model, sampling, JSON mode, token cap, extra switches), so a changed `configs/models.yaml` never replays old replies.
- **Seeds:** each model call gets its own seed, derived from the run seed, the role, the round and the attempt (`Agent.call_seed`). With the run seed on every call, the sampling noise repeated from turn to turn and from a rejected attempt to its retry: Qwen wrote the same plan word for word 13 times in two smoke runs, and a rebuilt request gave that plan again with the run seed but not with four other seeds (5 Dec).
- **NLLB input:** the service cleans each sentence the way NLLB's training data was cleaned (Moses punctuation normalization, non-printing characters, NFKC; `preprocess` in `infra/mt_service.py`). Without it NLLB dropped «quoted» Russian phrases, usually the communique wording: 16 of 17 quoted spans survive with it, 1 of 17 without (5 Dec).
- **Soft checks** (agent): a near-verbatim repeat of any of the agent's own earlier messages, or a plan (3 words or more) that is not in the instruction language, is re-asked, and on the last attempt the reply is taken as it is, so neither ever fails a run. The repeat check compares with every earlier message, since in stalemates Qwen alternated between two messages word for word (A, B, A, B; 5 Dec). The plan check ignores the JSON names the instructions use (`langcheck.plan_matches`); Qwen, told in Russian to negotiate in English, sometimes began its plans in English and kept English for the whole run (5 Dec). An understood offer that is null on every issue after the other side has spoken is only logged (`soft_flag`), not re-asked: the prompt allows null for anything not made clear, half of such readings followed a message with no figures, and the retry made Gemma invent options (5 Dec). A null or a word where `my_offer` or `accepted_terms` needs an option number is rejected as `invalid_offer`, whose retry message asks for an option number on every issue. A decision that contradicts the agent's own table is re-asked with the value worked out (5 Dec, `Agent.value_problem`): accepting terms worth no more than the walk-away value (`accept_below_walkaway`), or walking away from a proposal that, as the agent read it (all six issues read), is worth more (`walkaway_from_better`). The value comes from the agent's own `accepted_terms` or `their_offer_as_understood`, never from the other side's true offer, so a translation-induced misreading still counts as the agent's reading; an agent that keeps its decision is taken at its word. The A1 calibration showed why: Qwen wrote "19+5+25+1+10+4 = 31" (it is 64) and walked away from offers worth 48-61 to it.
- **Retries** ask afresh: the reason is appended to the turn message and the rejected reply is left out of the conversation. With it in, Qwen copied the rejected reply word for word (5 of 5 samples for a repeated message; without it, 3 of 5 wrote a new one; 5 Dec). Each turn logs why each attempt was rejected (`retry_codes`), the rejected replies themselves (`rejected_raw`) and any soft problem left in the reply taken (`soft_flag`), so gate G1 counts only format failures; a run that fails keeps the last rejected reply in its outcome's `error`.
- **Translations:** an LLM translation stopped by the token cap is delivered as produced and flagged (`channel.truncated`); an empty one fails the run, which is then redone.
- **Run order:** repetition first, then cell, pairing and model, so a stopped experiment leaves a balanced sample and the NLLB-heavy cells (B2, C1) are spread over the whole run. NLLB takes ~3 s per message when the laptop is otherwise idle and serves one request at a time.
- **Gates:** `python -m negmt.summary logs/pilot --aa logs/aa-test` prints the totals per negotiator and gates G1–G7 and G9 (PLAN.md §14).
- **Back-translation:** each MT system checks the other (NLLB's output is back-translated by Mistral, Mistral's by NLLB).
- **Results live on the laptop:** `logs/` and `cache/` are not in git, so copy them somewhere safe after every session.

## 1. In one paragraph

We are building a **research pipeline**, not an app. A Python program (the *runner*) plays about 2,000 negotiations between two LLM agents. Each agent has a role, a persona, a private score table and a private briefing it searches each turn. Every message goes through a pluggable **translation channel**, which either passes it on, translates it with one of two MT systems, or round-trips it. Everything is logged to files. A second set of scripts (the *analysis*) turns the logs into negotiation metrics and a translation-error analysis, then into the tables and figures for the paper. There is no UI and no fine-tuning; everything runs from the command line.

## 2. Components

| # | Component | What it does | Status |
|---|---|---|---|
| 1 | **Scenario and scoring** (`scenario.py`, `ostra.yaml`) | Issues, options with EN/RU labels, points, BATNAs (per role, and per negotiator model with `batna_by_model`: a run uses `Scenario.for_models`); utility of any deal, Pareto frontier, Nash point | done |
| 2 | **Cells** (`cells.py`, `cells.yaml`) | The 12 experimental conditions and the 2 persona pairings → one run spec per negotiation | done |
| 3 | **Prompt builder** (`prompts.py`, `configs/prompts`) | Renders each agent's prompts in its *instruction language* from layers: situation, persona, score table, rules | EN done; RU drafted, with the reviewer |
| 4 | **Retriever** (`rag.py`, `corpus.py`) | Splits the briefing books into sections; returns the 3 most relevant per turn, from the agent's own book in its instruction language, leaving out sections it has already shown | done (BGE-M3; hashing fallback for tests) |
| 5 | **Agent** (`agent.py`) | Builds the turn context, calls its model, checks the reply (format, options, language), retries | done |
| 6 | **Model client** (`llm/openai_compat.py`) | Talks to any OpenAI-compatible server: vLLM on FINKI, llama.cpp on the laptop, or a hosted API | done; tested against llama.cpp |
| 7 | **Translation channel** (`channel.py`, `translation/`) | Decides per message whether and how to translate, logs it, and checks numbers and units | done; NLLB service and LLM translator tested on the laptop |
| 8 | **Protocol** (`protocol.py`) | Turn order, accept/confirm rules, end of the talks | done |
| 9 | **Orchestrator** (`orchestrator.py`) | Plays one negotiation end to end and scores it | done |
| 10 | **Runner** (`runner.py`), **cache** (`cache.py`) | Runs the whole grid in parallel (several negotiators per experiment), resumes after crashes, prints progress, records which checkpoint answered, stores every model reply | done |
| 11 | **Analysis** (`analysis/`, `backtranslate.py`, `mtcompare.py`, `qe.py`) | Outcome metrics; back-translation, quality scores, LLM judge, human check; statistics and figures | all done 29 Nov (summary, analysis, back-translation, G8 comparison, judge, CometKiwi); tested with fakes and the laptop stand-ins, not yet on real logs |
| 12 | **Infrastructure** (`infra/`) | NLLB service, laptop stack (`infra/local/`), SLURM job scripts (negotiations on 4 or 2 GPUs, gate G8, phase 2), download manifests and script; no SSH tunnel needed, because the runners run inside the jobs | laptop stack done and used 28 Nov; FINKI scripts written, untested |

## 3. How the pieces talk to each other (plain language)

**The short version.** Every model runs as its own small web server on the GPU node. The runner, a normal Python program, sends it a question as an HTTP request and gets the answer back. The agents never talk to each other directly. Every message goes through the runner, which also decides whether it gets translated.

**Who holds what.**
- **A model server** (for example vLLM serving Qwen3.8-27B on GPU 0) holds only the model weights. It has no memory of earlier requests. Each request contains everything the model needs: the system prompt, the conversation so far as that agent saw it, and this turn's briefing excerpts. That is why one server can play *both* sides of a negotiation, and many negotiations at once, without mixing them up.
- **The runner** holds the agents. An "agent" is just a Python object: its persona, its score table, its conversation history and its language settings. The runner also holds the protocol state (whose turn it is, whether someone has accepted) and writes the log.
- **The translation servers** (NLLB and Hy-MT2) only translate. They receive text, a source language and a target language, and return the translation.

**What happens to one message**, here Aldoria (English) writing to Veskaria (Russian) in cell B3:
1. The runner asks the retriever for Aldoria's 3 most relevant briefing sections and drops any it has already shown her. This is a fast in-memory search (BGE-M3 embeds the query on a GPU or the CPU).
2. The runner sends the Qwen server Aldoria's system prompt, history and excerpts (`POST http://localhost:8000/v1/chat/completions`) and asks for a reply in a fixed JSON format.
3. The reply comes back with a public `message` and private fields (the offer, what Aldoria thinks Veskaria offered, accept or not). The runner checks it and retries if it is broken.
4. The runner sends only the `message` to the Hy-MT2 server (`localhost:8002`): "translate from English to Russian".
5. The Russian text is added to Veskaria's history. On Veskaria's turn, the same steps run in the other direction.
6. After every turn, the runner appends a record to the log: what was sent, what came back, the translation, timings and token counts.

**Many negotiations at once.** The runner plays up to 48 negotiations in parallel threads (both negotiators together). Each one waits for its own replies, while the vLLM servers batch the requests together on the GPU. That batching is what makes 2,000 negotiations take hours rather than weeks.

**Outside the node.** During the runs, nothing leaves the GPU node: no internet and no external AI service. The internet is needed only once, before the runs, to download the model weights. After the runs, the log files are copied to a laptop for analysis, or analysed on the cluster.

**The analysis phase** works the same way. The judge (Gemma 4 31B) and the back-translator (TranslateGemma 27B) are servers too. The analysis scripts send them every translated message in large parallel batches.

## 4. Where things run and what space they use

**Phase 1: negotiations.** One SLURM job on one node ([infra/slurm/serve_models.sbatch](infra/slurm/serve_models.sbatch)). Conversations at once are *computed* from the models' configuration files, for full-length (~11,000-token) conversations:

| GPU | 4-GPU layout (default) | 2-GPU layout (`LAYOUT=2`) |
|---|---|---|
| 0 | vLLM :8000, Qwen3.8-27B-FP8 (30.9 GB): ~43 conversations | Qwen3.8-27B-FP8 + vLLM :8002 Hy-MT2-7B (16.1 GB): ~17–30 |
| 1 | vLLM :8001, Gemma 4 31B FP8 (33.3 GB): ~20 conversations | Gemma 4 31B FP8 + NLLB service :8003 (~7 GB) + the runners' BGE-M3: ~15–21 |
| 2 | vLLM :8002 Hy-MT2-7B + NLLB service :8003 + the runners' BGE-M3 | – |
| 3 | spare; vLLM :8004 TranslateGemma for the pilot's translator comparison | – |

Both layouts take about the same time, because the two negotiators set the pace.

**Phase 2: analysis.** A later job; 2 GPUs are enough:

| GPU | Server (port) | Model |
|---|---|---|
| 0 | vLLM (8004) | TranslateGemma 27B for back-translation (54.9 GB, BF16) |
| 1 | vLLM (8001) | Gemma 4 31B FP8 as error judge; afterwards Qwen3.8-27B-FP8 as second judge (150 messages) and CometKiwi |

**GPU memory per conversation** (*computed* from config.json, BF16 cache): Qwen3.8-27B keeps a full per-token cache in only 16 of its 64 layers, about 64 KB per token plus a fixed 0.15 GB per conversation for its linear-attention layers. Gemma 4 31B keeps one in 10 of its 60 layers (about 80 KB per token), plus a capped 0.84 GB for its 1,024-token sliding window. With BF16 weights, Gemma would leave room for only ~3 conversations on one A100, which is why both negotiators use FP8 weights (vLLM's weight-only kernels on the A100). The longest *measured* context is ~11,000 tokens, so `--max-model-len 16384` is enough.

**Disk (project storage on the cluster):**

| What | Size |
|---|---|
| Model weights, proposed set ([infra/models-finki.txt](infra/models-finki.txt): Qwen FP8 30.9, Gemma FP8 33.3, TranslateGemma 54.9, NLLB 17.6, Hy-MT2 16.1, BGE-M3 2.3, CometKiwi 2.3) | 157 GB |
| BF16 copies of both negotiators, only if FP8 fails ([infra/models-finki-bf16.txt](infra/models-finki-bf16.txt)) | 118 GB |
| vLLM container image + a Python environment | ~20 GB |
| Run logs (*measured* 192 KB per 4-message negotiation, so ~0.4 MB per full one × ~2,400) | ~1 GB |
| Response cache, analysis tables, figures | ~1–2 GB |
| **Total** | **~180 GB** without the BF16 copies, **~299 GB** with them (request 200 GB minimum, 300 GB to be safe) |

- **CPU and RAM:** the runner, the retriever and the statistics are light, needing a few CPU cores and a few GB of RAM. The node has 48 cores and 1 TB of RAM.
- **Your laptop** (*measured* 28 Nov): code, tests and the stand-in stack. llama.cpp's official `llama-server` with Qwen3-4B-Instruct (2.5 GB, GGUF), the NLLB service with nllb-200-distilled-600M (2.5 GB) and BGE-M3 (2.3 GB) run together on the CPU with 24 GB of RAM. One negotiation takes 15–29 minutes: about 2–3 minutes per reply and 30–50 seconds per translation while the chat model is busy. Model files live in `models/`, which is not committed.

## 5. Is there a database? No, and here is why

Everything is stored as **plain files** in the project folder:

| What | Format | Why |
|---|---|---|
| One negotiation | `logs/<experiment>/<run-id>.jsonl`: one JSON line for the run settings (incl. both system prompts and the git version), one per turn, one for the outcome | Append-only, human-readable, easy to copy and archive; a file exists only when the run finished, which is what makes resuming safe |
| What served a run | `logs/<experiment>/_serving-<time>.json`: the checkpoint behind each model name, as the servers report it | Records FP8 vs BF16 and exact revisions without trusting the config |
| Model replies | `cache/<hash>.json`, one file per request | Re-running or re-analysing never calls a model twice |
| Analysis tables | Parquet/CSV in `results/` | Fast to load with pandas |
| Human labels | a spreadsheet (CSV/XLSX) exported for the reviewer and imported back | Easy for a non-programmer |

Why no database server:
- the data is small (well under 1 GB);
- it is written once and only read afterwards;
- a cluster job is not a good place to run a database service;
- files are trivial to version, copy, zip for the public release, and inspect by hand.

If we ever want SQL, **DuckDB** (a Python library with no server) can query the JSONL and Parquet files directly.

## 6. How it is set up, step by step

1. **Access (you and the supervisor).** OSC lab approval, an eduGAIN login, your SSH key added to the portal, and eduVPN installed on your laptop. You can then log in with `ssh <user>@<front node>`.
2. **Hugging Face (you).** A free account and a token (done 29 Nov: TranslateGemma access granted, CometKiwi licence accepted). The token goes in `.env` on the cluster, never in git.
3. **Code.** On the front node, `git clone` the repository into the project folder and create the Python environment (`python -m venv .venv && .venv/bin/pip install -e ".[finki]"`: runner, NLLB service, BGE-M3, analysis, judge), or use the container from step 5. CometKiwi needs its own environment, because unbabel-comet pins older numpy and pandas: `python -m venv .venv-qe && .venv-qe/bin/pip install torch unbabel-comet` (the phase-2 job finds it as `QE_PYTHON`).
4. **Model weights.** On the front node: `HF_TOKEN=… bash infra/fetch_models.sh infra/models-finki.txt $PROJECT/models` (157 GB at pinned revisions; resumable, restarts stalled transfers, reports HTTP errors). All nodes see the same storage, so the GPU nodes need no internet.
5. **Container.** `apptainer pull vllm.sif docker://vllm/vllm-openai:<version>`, choosing a version that loads both `Qwen3_5ForConditionalGeneration` and `Gemma4ForConditionalGeneration`; or build it on the laptop with Docker and upload it if the cluster can't pull. The same image serves every model.
6. **Test job.** `sbatch infra/slurm/serve_models.sbatch configs/experiments/smoke-finki.yaml` (on 2 GPUs: `sbatch --gres=gpu:2 --export=ALL,LAYOUT=2 …`). It starts the servers on their GPUs, waits until each answers, writes `logs/serving-<job>.txt` (GPUs, vLLM version), runs `--check`, then 24 negotiations (one per cell variant and negotiator), and stops. Read the result with `python -m negmt.summary logs/smoke-finki`.
7. **Pilot and main jobs.** The same job script with `configs/experiments/pilot.yaml configs/experiments/aa-test.yaml` (gates: PLAN.md §14), then `main.yaml`. The runner runs inside the job next to the servers, so everything stays on `localhost`. If a job is killed or hits its time limit, resubmitting it continues where it stopped, because finished runs are skipped; jobs can therefore be any length.
8. **Results.**
   - Logs are written to `logs/` in the project folder; we copy them to the laptop with `rsync` over eduVPN.
   - Raw logs are **not** committed to GitHub. Code, configs and summary tables are.
   - The full logs are published as a zipped release (Zenodo DOI) with the paper.

## 7. Repository layout

```
llm-negotiations-across-languages/
├── PLAN.md · ARCHITECTURE.md · CHECKLIST.md · README.md · .env.example (never commit .env) · .gitattributes
├── configs/
│   ├── scenario/ostra.yaml            issues, options (EN/RU labels), points, BATNAs
│   ├── cells.yaml                     A1–A4, B1–B3, C1–C2 + persona pairings
│   ├── roles/{aldoria,veskaria}.{en,ru}.md      country briefs (system prompt layer)
│   ├── personas/{hawk,dove}.{en,ru}.md
│   ├── prompts/{system,turn,retry}.{en,ru}.j2 · languages.yaml · errors.yaml (retry reasons per language)
│   ├── glossary.yaml                  fixed EN→RU terms, checked automatically
│   ├── corpora/{aldoria,veskaria}/{en,ru}/*.md  briefing books (parallel files)
│   ├── models.yaml                    model servers and translators (the hosted line-up frozen on 5 Dec)
│   └── experiments/  smoke-local · smoke-local-llm (laptop) · smoke-finki · pilot · aa-test · main
├── src/negmt/
│   ├── scenario.py  cells.py  schemas.py  prompts.py  corpus.py  rag.py  agent.py  errors.py
│   ├── materials.py  textcheck.py  review.py      Russian materials: checks, review sheet
│   ├── protocol.py  orchestrator.py  channel.py  runner.py  cache.py  langcheck.py  logio.py  summary.py
│   ├── llm/          base.py · openai_compat.py · fake.py
│   └── translation/  base.py · identity.py · roundtrip.py · nllb.py · openai_mt.py · fake.py
│   ├── analysis/     tables.py · stats.py · report.py · figures.py   (python -m negmt.analysis)
│   ├── backtranslate.py · mtcompare.py (gate G8) · qe.py (CometKiwi)
├── analysis/out/   generated reports (not committed)
├── infra/      mt_service.py (NLLB) · local/README.md (laptop stack) · slurm/{serve_models,g8,analysis}.sbatch
│               fetch_models.sh · make_manifest.py · models-{finki,finki-bf16,laptop}.txt (pinned downloads)
├── docs/       requests/ (FINKI request) · russian-review/ (reviewer guide, review sheet, notes, back-translation)
├── planning/   scenario_check.py · compute_model.py
├── tests/      unit tests + end-to-end tests with fake models and translators
└── paper/      MIPRO LaTeX template · figures/ · tables/
```

## 8. Data formats

### 8.1 Agent output per turn (enforced with a JSON schema)

```json
{
  "message": "text for the other delegation, in your dialogue language, ≤150 words",
  "my_offer": {"filling": 0, "release": 4, "compensation": 0, "electricity": 4, "monitoring": 3, "communique": 2},
  "their_offer_as_understood": {"filling": 1, "release": 3, "compensation": null, "electricity": 2, "monitoring": 3, "communique": 0},
  "decision": "continue",
  "accepted_terms": null,
  "plan": "private, ≤40 words, instruction language"
}
```

Validation rules:
- every issue is present in `my_offer`, with valid option numbers;
- `accepted_terms` is required exactly when `decision` is `accept`;
- the language of `message` must match the agent's dialogue language.

On failure, the agent is re-asked with the error, at most twice. After that the run is marked `error`. Option numbers are language-neutral and the other side never sees them, which is how we measure comprehension.

### 8.2 Log file (`logs/<experiment>/<run-id>.jsonl`)

- **First line:** the run spec (cell, persona pairing, seed, first mover, languages, model, channel) plus `meta` with the git version and both agents' full system prompts.
- **One line per turn:**

  ```json
  {"type": "turn", "run_id": "main/qwen3.8-27b/B3-swap/P2/017", "turn": 7, "round": 4, "speaker": "veskaria",
   "model": "qwen3.8-27b", "instr_lang": "ru", "dialog_lang": "ru", "retrieved": ["veskaria/02-hydrology-study#c1"],
   "prompt_sha": "…", "turn_message": "…what the agent was shown this turn…", "raw": "…", "output": {…},
   "lang_detected": "ru", "retries": 1, "retry_codes": ["repeated_message"], "soft_flag": null, "rejected_raw": ["…"],
   "usage": {"input_tokens": 6120, "output_tokens": 402}, "ms": 2140,
   "comprehension": {"correct": 5, "wrong": 1, "missing": 0},
   "channel": {"mode": "mt", "system": "hy-mt2-7b", "src": "ru", "tgt": "en",
               "source_text": "…", "delivered_text": "…", "pivot_text": null, "ms": 840,
               "numbers_missing": ["35 volume"], "numbers_extra": ["35 money"], "truncated": false}}
  ```

- **Last line, the outcome:**

  ```json
  {"type": "outcome", "status": "deal | illusory | walk_away | timeout | error", "turns": 7, "rounds": 4,
   "terms": {"aldoria": {…}, "veskaria": {…}}, "utility": {"aldoria": 68, "veskaria": 72}, "joint": 140,
   "pareto_distance": 0, "nash_product": 621, "below_batna": []}
  ```

  `nash_product` is filled only when both sides beat their BATNA. `below_batna` lists any side that accepted a deal worse than walking away. Illusory agreements, walk-aways and timeouts pay each side its BATNA; for illusory agreements we also record the two believed deals. The run's own walk-away values are in the header's `meta.batna` (they can differ by negotiator model); the summary and the analysis value each run with them.

### 8.3 Judge output (one per translated message)

```json
{"errors": [{"category": "semantic | pragmatic | cultural", "type": "number | omission | … | register",
             "severity": "minor | major | critical", "offer_relevant": true,
             "span_source": "…", "span_translation": "…", "note": "…"}],
 "tone": {"source": {"assertiveness": 4, "politeness": 2, "commitment": 5},
          "translation": {"assertiveness": 3, "politeness": 3, "commitment": 4}}}
```

## 9. The negotiation protocol

```
OPEN ──X: continue (counter-offer)──▶ OPEN  (other side's turn)
OPEN ──X: accept(T_x)──▶ PENDING(T_x) ──Y: accept(T_y), T_y == T_x──▶ DEAL
                                       ──Y: accept(T_y), T_y != T_x──▶ ILLUSORY  (both think they agreed)
                                       ──Y: continue──▶ OPEN       (acceptance lapses)
any state ──walk_away──▶ WALK_AWAY      after 2×10 messages ──▶ TIMEOUT      unrecoverable failure ──▶ ERROR
```

- Agents alternate, 10 messages each, and the first mover alternates by run.
- An acceptance on the last message gets one extra reply; the prompt tells that agent the limit has been reached.
- Agents know the message limit, their own scores and their own briefing. They do not know the other side's scores, and they are never told that messages are translated.

## 10. Translation channel and MT systems

| Cell type | Sender → receiver dialogue | Channel action |
|---|---|---|
| A1–A4, B1 | same language | pass through (we check the languages really are equal) |
| B2 / B3 | EN ↔ RU | translate with MT1 (NLLB) / MT2 (Hy-MT2) |
| C1 / C2 | EN → EN | EN→RU→EN round trip with MT1 / MT2 |

Every adapter implements `translate(text, src, tgt) -> TranslationResult{text, system, ms, meta}`:
- **NLLB-200 3.3B:**
  - runs behind `infra/mt_service.py`, a small web service on the GPU;
  - translates sentence by sentence (a rule-based splitter: after . ! ? … followed by a capital letter, digit or quote), in one batch per message, using language codes `eng_Latn` / `rus_Cyrl`;
  - the same service runs nllb-200-distilled-600M on the laptop CPU (*measured* 5–8 s per message alone, 30 s next to the chat model) and nllb-200-3.3B on a FINKI GPU.
- **Hy-MT2-7B:** served by vLLM and called through the chat API with its model card's "Default Translation" prompt (one user message, no system prompt; `prompt_style: hy-mt2`). It translates one whole message, with no extra context. Its card says to build vLLM from source, but its config is the standard `HunYuanDenseV1ForCausalLM` (no custom code); confirmed in the FINKI setup test, with TranslateGemma as the ready fallback.
- **TranslateGemma 27B** (back-translation; MT2 if Hy-MT2 fails G8), `translation/translategemma.py`: its chat template takes one user message whose content is a single entry `{type: text, source_lang_code, target_lang_code, text}`. Default mode `rendered`: the client renders that with the checkpoint's own chat template (`TRANSLATEGEMMA_PATH`) and sends it to `/v1/completions`, so nothing depends on vLLM passing the extra keys through. Mode `parts` sends the structured content to the chat API instead (used when no tokenizer is on disk). Greedy decoding.
- **Number-and-unit check** (`textcheck.compare_quantities`, on every translated message): each number is read with its unit (volume, money, percent, years) in both languages: digits, words («двадцать три», "five hundred"), compound adjectives ("5-year" = «пятилетний»), the Russian decimal comma and thousands space. Calendar years carry no unit. Mismatches are logged as `numbers_missing` / `numbers_extra` and are candidate semantic errors. In the laptop smoke run it flagged 17 of 48 translated messages, all real errors ("25 bcm" → «25 миллиардов долларов»; bcm → barrels, centimetres, "billion metres"; 500 → 50 million). The first, digits-only version raised 11 false alarms out of 12 flags and missed every unit error. Since the pilot, `textcheck.classify_changes` sorts the mismatches by kind (unit changed, unit lost, number lost, number added, unit added); a unit added to a bare number alone («фонд 250 млн» → "a $250 million fund") is usually right and is not counted as an error (pilot: 289 of the 314 flagged translations had a real error).

### 10.1 The Russian prompt materials

The Russian files mirror the English ones line for line (templates), paragraph for paragraph (personas, country briefs) and heading for heading (briefing documents), so every Russian segment pairs with its English source. `python -m negmt.review` then runs four steps:
- `check`: numbers, template code, glossary terms (`configs/glossary.yaml`), leftover English, no mention of translation, matching structure;
- `backtranslate`: machine back-translation with Opus-MT (ru→en), a system the study does not use, so the materials are not tuned towards our own MT systems; chrF against the English flags meaning shifts in longer segments;
- `export`: the reviewer's spreadsheet (`docs/russian-review/review-sheet.xlsx`) with flags, translator's notes, the glossary and a rendered example prompt;
- `apply`: writes the reviewer's corrections back into `configs/`, refusing rows whose draft changed after the export.

Retry messages are worded in the agent's instruction language: the agent rejects a reply with an error code (`errors.py`), and the prompt builder words it from `configs/prompts/errors.yaml`. Russian also needs plural endings after numbers (`plural_ru`) and the genitive of the country name (`name_gen` in `ostra.yaml`).

## 11. Models and settings (`configs/models.yaml`, proposed)

| Name | Server | Settings |
|---|---|---|
| `qwen3.8-27b` | vLLM :8000, `Qwen/Qwen3.8-27B-FP8` | thinking off (`enable_thinking: false`), model card's non-thinking sampling (top_p 0.8, top_k 20, presence penalty 1.5), temperature 0.7, a fixed seed per run, JSON schema output |
| `gemma-4-31b` | vLLM :8001, `RedHatAI/gemma-4-31B-it-FP8-dynamic` | thinking off, temperature 0.7, seed, JSON schema output |
| `hy-mt2-7b` | vLLM :8002, `tencent/Hy-MT2-7B` | Hy-MT2 card prompt and sampling (top_k 20, top_p 0.6, repetition penalty 1.05, temperature 0.7), checked 29 Nov |
| `nllb-200-3.3b` | NLLB service :8003, `facebook/nllb-200-3.3B` | beam search (4), sentence by sentence, fp16 |
| `translategemma-27b` | vLLM :8004, `google/translategemma-27b-it` (gated) | model card's structured prompt rendered with its own template, greedy decoding |
| `local-small` | llama.cpp `llama-server` :8080 (laptop, official CPU build b12831) | development stand-in: Qwen3-4B-Instruct-2507 Q4_K_M (GGUF, CPU), JSON schema through a grammar (`schema_style: json_object`) |
| `local-small-mt`, `nllb-200-600m` | :8080, NLLB service :8003 (laptop) | stand-ins for MT2 and MT1 |
| `remote-dev` | any hosted OpenAI-compatible API | optional quick tests only; URL, model and key from `.env` |
| `ollama-small` | Ollama :11434 | the same through Ollama, if installed |

Every experiment names its models; `python -m negmt.runner <experiment> --check` sends one small request to each and prints the checkpoint behind each name. vLLM serves every model under its `models.yaml` name (`--served-model-name`), so the config does not change between FP8 and BF16. The laptop stand-ins test the plumbing and are never part of the results ([infra/local/README.md](infra/local/README.md)).

## 12. Runner

- **Grid:** `python -m negmt.runner configs/experiments/main.yaml` expands cells × persona pairings × repetitions × negotiators (960 runs per model, 1,920 in total; the models are interleaved so both servers stay busy). `--dry-run` lists the plan; `--check` pings every model, translator and embedder.
- **Concurrency:** up to 48 negotiations run in parallel threads, and the servers batch their requests.
- **Progress:** one line per finished run, with elapsed time and an estimate of the time left, flushed so a SLURM log shows where the job is.
- **What served the run:** `_serving-<time>.json` in the log folder (checkpoint per model name).
- **Resume:** runs that already have a log file are skipped. A crashed run leaves no log and is redone; infrastructure failures are reported, not logged.
- **Cache:** every reply is stored by a hash of model, prompts, schema, seed, temperature and the client's settings, so replaying a run reproduces it exactly (re-asking the hosted models would not, see §0).
- **Settings:** server addresses come from `.env` or the SLURM job's environment.

## 13. Analysis pipeline

Commands (done 29 Nov; tested with fakes and the laptop stand-ins). Phase 2 runs them all in one job: `sbatch infra/slurm/analysis.sbatch logs/main`.
- `python -m negmt.analysis <log folders> --out <dir> [--labels labels.csv]`: four tables (runs, offers, readings, messages), descriptives per cell, the planned contrasts with Holm correction, translation-attributable misreading per issue, the RU-home advantage, error-to-outcome links, models (logit, Cox, mixed model for concessions, GEE for comprehension; reported as "not estimable" instead of failing on small data) and four figures (PDF + PNG).
- `python -m negmt.backtranslate <messages.csv> --out <file>`: back-translates every MT message with TranslateGemma, or with NLLB-3.3B when TranslateGemma was the forward system; chrF and the number-and-unit check against the source; optional CometKiwi; resumable.
- `python -m negmt.mtcompare <pilot logs> --systems hy-mt2-7b translategemma-27b`: gate G8 (number errors, CometKiwi, the statement formulas in `configs/mt_probe.yaml`) and its verdict.
- `python -m negmt.judge label <backtranslation.csv> --model gemma-4-31b --out <dir>`: the error judge. Guidelines in `configs/judge/guidelines.md` (the categories and types of PLAN.md §10, severities, tone scales; examples from the stand-in errors); the scenario's options in both languages; JSON schema output (§8.3), greedy; category forced to agree with the type; unparseable replies kept and marked. Writes one row per error span (`labels-*.csv`, which `--labels` of the analysis reads) and one per message (`messages_judged-*.csv`: worst severity per category, tone and tone drift).
- `python -m negmt.judge offers <logs> --model gemma-4-31b`: optional offer extraction from each message and from its translation (sender consistency vs translation change).
- `python -m negmt.judge sample | import | agree`: the reviewer's 150-message stratified spreadsheet (judge's labels hidden; drop-down severities per category), importing it back, and Cohen's kappa between any two label tables (judge vs reviewer, judge vs second judge).

0. **Quick check** (done): `python -m negmt.summary <log folder>` prints, per run and in total, everything the pilot gates need (PLAN.md §14): reply validity, language compliance, outcome rates, missed deals, misreads per issue (split into wrong options and nulls), number/unit errors by kind, tokens per reply and minutes per run. G7 tests the difference in agreement rates (Newcombe interval) and checks that the identity channel changed no message; G9 measures speed over active time.
1. **Outcome metrics:**
   - status counts and rounds;
   - missed deals: no-deal endings where the offer on the table beat the walk-away value of the side that ended the talks;
   - utilities, joint utility, Pareto distance, Nash product and below-BATNA flags;
   - lose-lose on the monitoring issue;
   - concession curves and DANS move types, computed from `my_offer`;
   - comprehension per issue (and the difference from the same-language baseline), language compliance, message length, politeness markers, mentions of translation;
   - optional: the judge extracts the offer from each message text (sender consistency).
2. **Translation errors:**
   - extract every translated message;
   - back-translate it with TranslateGemma;
   - compute CometKiwi, chrF and the number-and-unit check (BERTScore dropped);
   - run the Gemma 4 judge (schema 8.3);
   - export a 150-message sample for the Russian reviewer and import the labels;
   - compute Cohen's kappa against the human labels, with Qwen3.8-27B as the second judge on the same 150.
3. **Linking errors to outcomes:**
   - turn-level: what happens in the 1–2 turns after an error;
   - run-level: regression of outcomes on error counts.
4. **Statistics and figures:** written straight into `paper/figures` and `paper/tables`.

## 14. Reproducibility and data release

- **Fully reproducible from the logs:** open weights, a seed for every call derived from the run, logged prompts and settings, the git version in every log, and cached replies. The hosted models do not repeat a reply from its seed under load, so the logs and the cache are the record; the checkpoints behind FINKI's model names are still to be confirmed.
- **Release:**
  - code and configs go on GitHub;
  - logs and annotations are zipped as a release, with a Zenodo DOI at camera-ready;
  - `.env` with the Hugging Face token is never committed.

## 15. Testing

| Level | What | Status |
|---|---|---|
| Unit | Scoring (Pareto 32 deals, Nash 68/72), protocol transitions incl. the confirmation turn, channel routing per cell, agent validation and retries, no repeated briefing sections, English and Russian prompts, corpus and retrieval, number-and-unit check (incl. the errors seen in the smoke run), Russian materials checks and review sheet, cache, client against a mock server (vLLM and llama.cpp forms), NLLB service and LLM translator, `.env` loading, summary; analysis on fakes with known outcomes, back-translation, TranslateGemma client, G8 comparison, judge, CometKiwi encoder | 301 tests passing (5 Dec) |
| End-to-end with fakes | A full negotiation for every cell × pairing; illusory agreement from a corrupting translator; timeout, walk-away, error, deal below BATNA; runner resume and crash reporting | passing |
| Laptop smoke | 12 negotiations with real small models (llama.cpp, NLLB-600M, BGE-M3), every channel type | done 28 Nov: 0 crashes, 0 retries, right languages; led to 4 fixes |
| Pre-FINKI checks | Chat templates with the real tokenizer files (thinking off, system turns, TranslateGemma's prompt, Hy-MT2's architecture); Hy-MT2 GGUF and CometKiwi on the laptop; judge, back-translation and G8 trials | done 29 Nov |
| A/A | C1 with an identity translator must match A1 (`aa-test.yaml`, 40 runs) | pilot |
| FINKI smoke | `smoke-finki.yaml`: one run per cell variant and negotiator (24) | first day of access |
| Pilot | `pilot.yaml`, 360 runs + translator comparison; gates G1–G9 (PLAN.md §14) | Dec 3–4 |

## 16. Build plan

| When | Step | Status |
|---|---|---|
| Thu 26 Nov | 1. Repo, scenario and scoring | done |
| Thu 26 Nov | 2. Protocol, channel, orchestrator, with fakes | done |
| Thu 26 Nov | 3. English prompts, personas, country briefs, briefing books | done; prompts approved, team review of the other materials still open (CHECKLIST §4) |
| Thu 26 Nov | 4. Model client (OpenAI-compatible), response cache | done |
| Thu 26 Nov | 9. Runner: grid, parallel runs, resume | done |
| Fri 27 – Sat 28 Nov | 5. Retrieval: BGE-M3 embeddings stored on disk, top-3 search | done 28 Nov |
| Fri 27 – Mon 30 Nov | 6. Translation adapters: NLLB service, Hy-MT2, TranslateGemma, number check | done 28–29 Nov; Hy-MT2 with its card's prompt, tried on the laptop |
| Fri 27 – Wed 2 Dec | 8. Russian drafts → reviewer → final | drafts and review sheet done 27 Nov; with the reviewer |
| Sat 28 Nov | Laptop smoke runs and fixes: number-and-unit check, no repeated excerpts, progress, summary, serving record, compute model v2 | done |
| Mon 30 Nov – Wed 2 Dec | 7. FINKI setup: container, weights, SLURM scripts | job scripts (negotiations 4/2-GPU, G8, phase 2), manifests and download script written; needs access |
| Thu 3 – Fri 4 Dec | 10. Pilot, translator comparison, freeze (git tag `v1.0-frozen`) | needs access |
| Sun 29 Nov – Wed 9 Dec | 11. Analysis code: summary, analysis, back-translation, G8, judge, CometKiwi | done 29 Nov; runs on the real logs after the main runs |

## 17. Open technical questions

- Does the login node reach Hugging Face, and how fast (157 GB)? Is there a storage quota?
- Can a vLLM server run inside a SLURM job? Can we build Apptainer images on the cluster?
- Which vLLM version loads both `Qwen3_5ForConditionalGeneration` and `Gemma4ForConditionalGeneration`, and how is the text-only flag spelled in it?
- Does prefix caching work for Qwen's hybrid (linear-attention) layers? If not, the main grid costs up to 50% more (still under a day).
- ~~Does vLLM pass TranslateGemma's structured prompt through the chat API?~~ Not needed: the client renders it with the checkpoint's own template (checked 29 Nov).
- The real speed on A100s, and whether FP8 changes the negotiators' Russian (pilot: read 5 transcripts per model).
- The Russian quality of the proposed negotiators, and Hy-MT2's real EN↔RU quality (pilot; its card's prompt is in place and ran on the laptop with the 7B GGUF). Does the FINKI vLLM image load Hy-MT2 (`HunYuanDenseV1ForCausalLM`)?
