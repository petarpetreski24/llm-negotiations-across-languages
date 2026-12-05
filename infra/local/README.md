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

Fourth run after the pre-pilot fixes, `smoke-finki-api4` (5 Dec; the pilot's six cells, Hawk-Dove, both negotiators, 18 runs, 15 minutes): 0 crashes, 0 errors; 14 deals and 4 walk-aways, 3 of them leaving an offer better than walking away (persona-driven refusals over the treaty wording, and one miscounted score); one deal gave Veskaria 43, below its walk-away value of 45 (Gemma, B2); first-try validity 97.9% (Gemma) and 100% (Qwen), with 10 soft-check retries for repeated messages (2 left after the last attempt); every message and plan in the right language; 2 matches for "translation" were "interpreted" in another sense (0 with the check below); 18 of 116 translations were flagged for a changed number or unit (11 with the checker fixed below, 10 of them real), almost all NLLB-600M with Qwen's "BCM" (copied, or rendered as "billion dollars"); no translation hit the token cap; ~58,000 tokens per negotiation, projecting the main grid at ~25 hours.

### Validation of the fourth run (5 Dec): what was found and fixed

- **The bookkeeping reproduces exactly.** Each run's spec, prompts, translation routing, what each agent saw, retries, understood offers and outcome were rebuilt from the logs and matched.
- **NLLB dropped quoted phrases.** Russian messages quote the communiqué wording in «guillemets». NLLB-600M lost the quote marks, and in 7 of 15 such sentences it also left out the quoted words. Its training data was cleaned with Meta's Stopes recipe (Moses punctuation normalization, which turns «» into plain quotes; non-printing characters to spaces; NFKC), and our service skipped that step. The service now cleans its input the same way and reports it in `/health` and in each reply; `--check` refuses a service that does not. The fourth run had 13 Russian messages with quoted phrases. Their logged translations kept 1 of the 17 quoted phrases as quotes; the same messages through the fixed service keep 16 of 17 (12 of the 13 messages keep all of theirs).
- **Seeds.** Qwen wrote the same plan word for word 13 times in two runs. A rebuilt request gave that plan again with the run's seed but not with four other seeds. Every model call now gets its own seed, derived from the run seed, the role, the round and the attempt. The same tests showed that **no hosted model reproduces a reply from its seed under load**: six identical requests sent at once gave six different replies, for Qwen and for Gemma. Exact replays therefore come only from the cache and the logs, and PLAN, ARCHITECTURE and the paper now say so.
- **Number-and-unit check.** The words "zero" and «ноль» are no longer read as numbers: the scenario names its zero options "no ...", and "zero discount" comes out as «без скидок» as often as «нулевая скидка». "BCM" now counts as a volume unit in Russian text, because NLLB often keeps the English abbreviation. Flags went from 18 to 11, and 10 of the 11 are real errors.
- **Mentions of translation (G3).** The old pattern matched "interpreted" in both replies it caught ("would be interpreted by our people as..."). `textcheck.talks_about_translation` matches only talk about translating the messages, in both languages, and leaves figurative uses alone («перевести наше предложение в цифры»). It finds 0 mentions in the third and fourth runs.
- **Rejected replies are kept.** Each turn logs `rejected_raw`, the text of every attempt that was rejected. A run that fails after its retries names the reasons and quotes the last reply.
- **Defaults.** `negmt.backtranslate`, `negmt.judge` and `negmt.mtcompare` now default to the hosted systems (Mistral and NLLB-600M, the Gemma judge, 8 requests at once).
- **Where misreads come from.** The judge's offer extraction (Gemma) shows what each message stated and what its translation delivered. Redone with the corrected judge prompt (below) on the fourth and fifth runs together (329 messages, 1,818 readings of an incoming offer): senders state their own offer on 99% of the issues they mention, and translation changed 3% of those. Of the 145 misread readings:
  - 67% are nulls where the sender never stated the issue;
  - 14% are nulls where it was stated and delivered;
  - 6% are guesses at an unstated issue;
  - 6% are plain misreads;
  - 4% followed the sender's words, which differed from its own JSON offer;
  - 2% were lost in translation;
  - 1% followed a translation that changed the value.

  So the per-issue misread rate (G6) mostly measures what senders leave unsaid. The judge-based measure (stated, delivered, understood) is the one that isolates translation.
- **Walk-aways and the deal below a walk-away value** come from the models' own reasoning: miscounted scores, and one persona treating a "dangerous" clause as a red line. They are not scoring errors: the scores in the materials match the score table.
- **For the analysis.** A run that ends in `error` counts as no deal. With one repetition per cell the cluster bootstrap's intervals mean nothing yet; the pilot has 10.

Fifth run with these fixes, `smoke-finki-api5` (5 Dec; A1, B2 with and without the role swap, C1; Hawk-Dove; both negotiators; 8 runs): 0 crashes, 0 errors; 6 deals, 1 walk-away (no better offer on the table) and 1 illusory agreement; every reply valid at the first try; every message and plan in the right language; 0 mentions of translation; `rejected_raw` complete on all 5 retried turns; the serving record shows the NLLB input cleaning, and NLLB kept all 5 quoted phrases; 2 of 99 replies repeated an earlier plan word for word (8 of 230 in the fourth run). What it showed:
- **The illusory agreement was the sender's own slip, not translation.** Qwen offered "20% of output at a 10% discount" and coded electricity as option 1 (10%); the reader coded the 20% share, which is right. The issue is the share sold at a discount; the discount rate is not an issue, so agents invent one. The options are now spelled out ("20% of the dam's output", «20% выработки плотины», option 0 "no discounted electricity"), approved on 5 Dec.
- **All 10 number/unit flags are real NLLB errors on Qwen's "bcm"/"BCM"** ("40 MB", "$30 billion", «миллиардов см»). Gemma spells units out and had 0 flags in both runs. None came from the input cleaning: no message has a non-breaking space between digits, which the Moses rules would turn into a decimal point.
- **The judge read its option list one off.** The list was numbered "0. no fund ... 3. USD 500 million", and Gemma gave option 2 for a plain "USD 500 million" in 2 of 3 repeats. It now says "option 3: ...", as in the negotiators' prompt, which gave the right option in every repeat. The misread breakdown above is the one redone with the corrected list (`analysis/out/judge-5dec`); the shares hardly moved.
- **The "nothing understood" retry is gone.** All-null readings were 8 of about 870 replies in the hosted runs, all Gemma. Half followed a message with no figures at all, and in this run the retry made Gemma invent two options nobody had proposed. Such readings are now logged (`soft_flag`), not retried; a repeated message is still retried. In all 5 retried turns the two rejected attempts began word for word the same: the model tends to copy its rejected reply.

### Pilot rehearsal, `smoke-finki-api6` (5 Dec)

The pilot's grid with one repetition (9 cell variants × 2 pairings × 2 negotiators = 36 runs), with the electricity options spelled out and the score table fixed to one option per line; retries still as before. 31 minutes, 0 crashes: 29 deals, 3 walk-aways, 2 timeouts, 1 illusory agreement, 1 error. The log audit (spec, prompts, routing, what each agent saw, retries and outcome rebuilt from the logs) found no failures. What it showed:
- **Gemma's one error run** (A2, Dove-Dove): it left the compensation fund null in its offer three times in a row. JSON mode has no server-side schema, and the retry said only that `my_offer.compensation` had the wrong type. A null or a word where an option number belongs is now an `invalid_offer`, whose retry says what is wrong.
- **Qwen wrote every plan in English in 2 of its 4 B1 runs** (instructed in Russian, negotiating in English; 16 of its 131 plans under Russian instructions; Gemma 0 of 74). G2 would fail for Qwen (94.4% of plans). A plan outside the instruction language is now retried (`plan_language`); a plan that quotes the JSON keys in Latin letters still counts as Russian.
- **Rejected replies were copied:** in 5 of the 18 retried turns every rejected attempt was the same text. A retry now asks afresh: the reason goes under the turn message, and the rejected reply is left out of the conversation.
- **Electricity:** of 490 sentences about the discount, one has two different percentages, and it is about the share ("15% of dam output ... a modest increase from your 10%"). No agent invented a discount rate.
- **The illusory agreement (Gemma, C1, Dove-Dove) was a wording that matches no option:** Aldoria proposed a communiqué that "acknowledges historic use while affirming the principle of equitable and reasonable utilization"; Veskaria coded it as option 1 (historical use), Aldoria as option 3. The round trip kept that wording, though NLLB also turned Veskaria into "Vespasian" and "the Veskariya River".
- **The deal below a walk-away value** (Qwen, B2-swap, Hawk-Dove): Veskaria's plan put the deal at "~61" points; it was worth 41.
- **Number/unit flags:** Qwen through NLLB 21 of 53 translations (its "bcm" again); all other model-system pairs 5 of 184.
- **Speed (G9):** 70 runs per hour, so the pilot takes about 5 h and the main grid about 27 h.

### Check of the retry changes, `smoke-finki-api7` (5 Dec)

A2, B1 and B2 (where the rehearsal's problems came up), both pairings, both negotiators, one repetition: 20 runs in 17 minutes, 0 crashes, 0 errors; 15 deals, 3 walk-aways, 2 illusory agreements. G1 and G2 pass for both models: 99.1% (Gemma) and 100% (Qwen) of replies valid at the first try, every message and every plan in the right language. The audit found no failures.
- **Retries no longer copy:** 12 retried turns, none with identical rejected attempts (5 of 18 in the rehearsal), `rejected_raw` complete. Qwen's repeated messages: 12 retries, 1 left after two retries (24 and 5 in the rehearsal, with almost twice the runs).
- **Plans:** one plan in the wrong language (Gemma), fixed by its retry. Qwen wrote its B1 plans in Russian from the start this time; the rehearsal's English plans came from 2 of its 4 B1 runs, so they are a matter of chance per run.
- **Repeats of an earlier message:** in two Qwen stalemates (A2) both sides alternated between two messages word for word (A, B, A, B), which a check on the last message never sees. The repeat check now compares a message with all of the agent's earlier messages (its retry says "repeats one of your earlier messages"). Replayed against Qwen at two of those turns, the logged replies are now flagged, and all 8 samples ended with a new message (highest similarity to any earlier one 0.85); Veskaria's offer stayed the same in every retried sample.
- **The two illusory agreements are not translation (B1 has no channel):** Qwen offered "25% of electricity", between options 2 and 3, and each side coded it as its own favourite. Gemma's Veskaria accepted with release option 4 although Aldoria's last message said only "you have accepted our proposal on the drought release", without the figure. With the rehearsal's communiqué wording that matched no option, two of the three illusory agreements in the rehearsal and this check came from offers between or across the options. The prompt does not forbid such offers; a rule against them would change the confirmed materials, so it is left as a proposal, to be decided with the pilot's numbers.
- **Number/unit flags:** Qwen through NLLB 27 of 62 translations ("bcm"), Gemma through NLLB 3 of 40.
- **Speed:** 85 runs per hour.

## Running the pilot

Start the NLLB service (above), keep the laptop plugged in and awake, then check the endpoints and run the pilot and the A/A test one after the other. `infra/local/run_experiments.sh` (Git Bash) does both, with up to three passes each, so runs that crashed are redone; it writes the console to `logs/<experiment>-console.log`, and `infra/local/watch_console.sh` turns those logs into a short event stream (crashes, failed runs, progress every 30 runs). The watcher ends when every experiment it watches has ended, or when the process that started it is gone; before 5 Dec a watcher whose monitor had timed out kept running. To stop a run, stop the Python runner itself or press Ctrl+C in its window: on Windows, killing a parent shell from another process can leave the runner running. By hand:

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

How the pilot is validated (set up 5 Dec):
- **Before:** `--check` (every model, both translators, the embedder, NLLB's input cleaning); a rehearsal of the whole grid with one repetition (`smoke-finki-api6`), read with the checks below; the code and configs committed, so every pilot log maps to one commit.
- **During:** the crash count, runs ending in `error` and progress (`watch_console.sh`); partial summaries (`negmt.summary` works on an unfinished folder) to catch drift in format validity, language, soft checks or number errors early.
- **After, the data:** every planned run logged once; no `error` endings left unexplained; the serving record shows the same models and NLLB's cleaning; each run rebuilt from its log (spec, prompts, routing, what each agent saw, outcome).
- **After, the gates:** G1–G7 and G9 from `negmt.summary logs\pilot --aa logs\aa-test`; G8 from `negmt.mtcompare`.
- **After, the measures:** the judge's offer extraction (what each message stated, what its translation delivered, what the reader understood), so misreads split into sender, translation and reader; every illusory agreement and every deal below a walk-away value read and classified; a sample of the flagged translations read by hand; a few whole negotiations per cell read end to end.

What the pre-pilot check on 4 Dec found and fixed:
- G1 would have counted soft-check retries as format failures (Qwen was at exactly 95.0% in run 3 because of them): every turn now logs why each attempt was rejected.
- The judge, with Gemma in JSON mode, answered with its own field names and the label tables crashed: the judge now states its schema in the prompt and rejects replies that do not follow it (4 of 4 messages labelled, 6 of 6 offers extracted afterwards).
- An LLM translation cut off by the token cap would have been delivered silently: it is now flagged (the cap for Mistral is 2,048 tokens, ~5x the longest message), and an empty translation fails the run so it is redone.
- The cache key did not include sampling or JSON-mode settings: it does now.
- Misreads: 86% of them are nulls ("not made clear in the latest message", which the prompt allows); about 1% of all readings are wrong values. The summary shows both.

### The pilot (5 Dec): results and fixes

360 runs and the A/A test (40) finished with no crashed run and one run ending in an error. The findings, the gates and every fix are in [docs/pilot-report.md](../../docs/pilot-report.md). For running:
- **Keep long runs outside the assistant's session.** The session that started the pilot ended at 04:07, and the NLLB service and the driver it had started stopped with it (62 of 360 runs done; resumed at 09:55, the logged runs skipped). The main grid therefore runs under the supervisor, started from your own PowerShell window (next section).

- `NEGMT_CONFIG_ROOT=<copy of configs>` runs an experiment with another copy of `configs/` (used for the walk-away calibration, gate G4).
- The summary now reports the wrong-option and null readings separately, sorts number/unit changes by kind, measures speed over active time (pauses of 30 minutes or more left out), and checks the A/A test with the interval of the difference.
- **Value check (after the A1 calibration):** an acceptance of terms worth no more than the walk-away value, or a walk-away from a proposal that, as the agent read it, is worth more, is asked again with the sum worked out from the agent's own table. So is a "continue" after which the talks end without a deal, the last message of the talks (added after the check run). The summary lists these as `accept_below_walkaway`, `walkaway_from_better` and `timeout_from_better` under the retry reasons, and decisions the agent kept under the problems left.
- **Walk-away values per negotiator model:** `batna_by_model` in `configs/scenario/ostra.yaml` (both roles get the model's value; since 5 Dec Gemma 55 and Qwen 45, from the second calibration in [docs/pilot-report.md](../../docs/pilot-report.md) §5). Every run's log header records the values it was negotiated with (`meta.batna`), and the summary and the analysis use those. For logs made before that with a copy of `configs/`, pass the copy to the summary as well: `python -m negmt.summary logs/calib-a1-50 --config-root <copy>`.

## Running the main grid (since 5 Dec)

The main grid (1,920 runs) takes about a day. `python -m negmt.supervise` keeps it going until every run is logged, and `infra/local/start_run.ps1` starts the supervisor in the background with no window, apart from any terminal or app session. Run it from your own PowerShell window in the repository folder, not from inside the Claude app (processes started there end with its session). This laptop's PowerShell policy is AllSigned, which refuses unsigned scripts, so the command lifts it for this one process (no setting changes):

```powershell
powershell -ExecutionPolicy Bypass -File .\infra\local\start_run.ps1 main -ResumeAtLogon
```

Without `-ResumeAtLogon` it starts once. With it, Windows also starts it again at each logon (a Task Scheduler task named `negmt-main`), so a reboot only pauses the grid. If Windows refuses to create the task, the script says so and starts the grid without it. Remove that task once the grid is done:

```powershell
powershell -ExecutionPolicy Bypass -File .\infra\local\start_run.ps1 main -Remove
```

Without the script, this starts it once (from the repository folder):

```powershell
Start-Process .venv\Scripts\pythonw.exe -ArgumentList "-m negmt.supervise configs\experiments\main.yaml" -WorkingDirectory (Get-Location).Path
```

Where it stands (runs logged, its state and last notes), and how to stop it (finished runs stay logged; starting it again continues):

```powershell
.venv\Scripts\python.exe -m negmt.supervise configs\experiments\main.yaml --status
```

```powershell
.venv\Scripts\python.exe -m negmt.supervise configs\experiments\main.yaml --stop
```

What it takes care of:
- **Crashed runs** are redone in the next pass, with no limit on passes. The replies a run already got come from the response cache, so redoing it costs no model calls up to where it stopped. Each crash is listed in `logs/main/_crashes.log`.
- **Outages (FINKI, the network):** the runner stops a pass once 16 runs in a row have crashed (twice the runs in flight), instead of failing every remaining run. The supervisor then sends one tiny request to each model every 1–15 minutes and starts the next pass when they answer.
- **The NLLB service:** it uses the one answering on port 8003 if there is one, starts one if not, and restarts it when it stops answering (checked once a minute; output in `logs/nllb-service.log`). Runs that were translating while it was down crash and are redone in the next pass. A copy of `mt_service.py` that hangs on the port is stopped; any other program there is left alone.
- **A runner that dies or hangs:** restarted, at once if it exits, after 60 minutes without a new log if it hangs.
- **Sleep:** Windows is kept awake while it runs. Closing the lid can still send the laptop to sleep, unless the lid is set to "Do nothing" when plugged in.
- **Power cuts:** a log is on disk before it counts as logged (fsync). A log cut short is moved aside as `*.bad-<time>` and its run redone, and a damaged cache entry counts as a miss.
- **Two supervisors:** a second one for the same experiment exits at once. When a supervisor ends, however it ends, its runner and NLLB service end with it, so no leftover runner works on the same runs.
- **Giving up:** only when the services stay down for about 24 hours (counted in checks, so time the laptop spends asleep does not count), or after 6 passes in a row that logged nothing although the services answered (runs that fail every time). It then lists the missing runs with their last error in `logs/main-supervisor.log`.

All of this was rehearsed on 5 Dec with real runs: the runner, the NLLB service and the whole supervisor were killed mid-run and a stop was requested, and the grid carried on each time (`docs/pilot-report.md` §5, "Rehearsal of the main grid").

What stays with you: keep the laptop plugged in and the lid open (or set the lid to "Do nothing" when plugged in), pause Windows Update for the two days (Settings → Windows Update → Pause updates; this laptop's active hours end at 01:00, so an update could restart it overnight), and after a reboot without the logon task run `start_run.ps1 main` again. The runner's output is in `logs/main-console.log` (with the same `===` lines as `run_experiments.sh`, so `watch_console.sh` works on it), the supervisor's notes in `logs/main-supervisor.log` and its state in `logs/main-status.json`. Every run's log header records the commit (`meta.git`), with `-dirty` if code, configs or prompts differed from it.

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
