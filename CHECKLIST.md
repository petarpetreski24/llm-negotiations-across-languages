# Project checklist

Tracks every step from planning to submission. Updated after each step. Legend: `[x]` done, `[~]` in progress, `[ ]` to do, **(you)** needs the team.

Deadline: **Mon 21 Dec 2026** (MIPRO 2027, AIS track). Target submission: Sun 20 Dec.

## Now: what is waiting on whom (5 Dec)

FINKI gave us hosted models instead of GPUs (4 Dec): `qwen3.8-flash-next`, `gemma4-26b-a4b`, `mistral-small-3.2-24b` behind LiteLLM, with NLLB, BGE-M3 and CometKiwi on the laptop ([infra/local/README.md](infra/local/README.md)). English and Russian materials confirmed by the team (4 Dec).

| What | Who | By |
|---|---|---|
| ~~**Pilot**~~ (360 runs) and A/A test (40) done 5 Dec, analysed in [docs/pilot-report.md](docs/pilot-report.md): 15 findings, the fixes (prompt rules, value check, gates), walk-away values per negotiator model (Gemma 55, Qwen 45, second calibration) and G8 (Mistral is the stronger translator). The check run of the fixes (`pilot-fixcheck`, 84 runs) confirmed them and found three more (findings 13–15) | me | 5 Dec |
| Ask FINKI which checkpoints, quantization, vLLM version and context length are behind the three names (the paper needs them), whether the key is shared and has a daily or monthly cap, to keep the same checkpoints behind the names while the main grid runs (about a day), and to raise the key's limit (100k tokens/min now; ~300k would cut the main grid from ~1 day to ~8 h) or for a second key | **you**, with the supervisor | before the main runs |
| Back up `logs/` and `cache/` after every session (they are not in git) | **you** | ongoing |
| ~~Native check of the new Russian texts: the retry sentences `repeated_message` and `plan_language` («заметка в поле "plan" должна быть написана на русском языке», 5 Dec) in `configs/prompts/errors.yaml` (`nothing_understood` is no longer sent, 5 Dec) and the two retry sentences of the value check (5 Dec, after the A1 calibration): `accept_below_walkaway` «по вашей таблице баллов сумма баллов условий в поле "accepted_terms" равна {value}, то есть не больше, чем вы получите при выходе из переговоров без соглашения ({walkaway}); сложите баллы ещё раз и заново примите решение» and `walkaway_from_better` (the same for "their_offer_as_understood", «то есть больше»), and `timeout_from_better` (5 Dec, after the check run: «… равна {value}, то есть больше, чем вы получите без соглашения ({walkaway}); это последнее сообщение переговоров, и если вы не примете предложение, они завершатся без соглашения; сложите баллы ещё раз и заново примите решение»); the electricity options reworded on 5 Dec («без льготной электроэнергии», «10% выработки плотины» … «40% выработки плотины», `configs/scenario/ostra.yaml`); the four sentences added to `configs/prompts/system.ru.j2` after the pilot (5 Dec): «Прежде чем принять условия или выйти из переговоров, сложите по этой таблице баллы обсуждаемых условий: принимайте только условия, которые стоят больше 45 баллов.» (55 in Gemma's runs, with the same «баллов»), «Каждый вопрос решается выбором одного из пяти вариантов вашей таблицы баллов; у другой делегации те же варианты. Предлагайте и принимайте только эти варианты: без промежуточных значений, без сочетания двух вариантов и без собственных вариантов.», «В каждом сообщении, начиная с первого, … называя цифры или формулировку вашего варианта по каждому из шести вопросов …» and «"my_offer": ваше текущее полное предложение, то же, что изложено в вашем сообщении …»~~ approved by the team 5 Dec | reviewer | before the main runs |
| Approve G9's new limit for the hosted key (main grid ≤ 48 h) and G8's new form (Mistral vs NLLB, PLAN.md §14) | **you** | before the pilot |
| Keep the laptop on, plugged in and awake during the runs (pilot ~5 h, main ~1 day) | **you** | during the runs |
| Author list (4 authors) and affiliations into `paper/main.tex`; Overleaf project from `paper-overleaf.zip` | **you** | before writing results |
| Paste the abstract submitted to MIPRO on 24 Nov, to reconcile with the draft (200 words max) | **you** | before writing results |
| Ask the OSC lab for its required acknowledgement sentence | **you** | before submission |
| Russian reviewer labels 150 translated messages for the judge check (9–14 Dec) | **you** | after the main runs |
| ~~Pilot and main-grid configs for the hosted models; per-model gate report~~ done 4 Dec; ~~validation of the fourth smoke run~~, ~~pilot rehearsal and retry check~~ done 5 Dec; ~~pilot analysis, fixes and calibration~~, ~~check run of the fixes~~ done 5 Dec. Decided 5 Dec: no value check on proposals (pilot report finding 13). ~~Smoke run of A3, A4 and C2; the supervisor that keeps the main grid going~~ done 5 Dec (pilot report §5, finding 16; `infra/local/README.md`, "Running the main grid"). ~~Rehearsal of the main grid on the code to be frozen, with four interruptions~~ done 5 Dec (pilot report §5). ~~Freezing (`v1.0-frozen`)~~ done 5 Dec. The main runs start from your own PowerShell window (pilot report §6) | me | after the pilot |
| ~~Paper skeleton~~ done 29 Nov (`paper/`); next: fill in results after the runs | me | from the main runs |

## 0. Planning (done 25 Nov)

- [x] Confirm MIPRO deadline and format (6 pages incl. references, LaTeX template)
- [x] Related-work search and novelty check
- [x] Study design: 12 conditions × 2 persona pairings, metrics, statistics ([PLAN.md](PLAN.md))
- [x] Scenario "Ostra River crisis" calibrated by script ([planning/scenario_check.py](planning/scenario_check.py))
- [x] ~~$20 budget plan~~ superseded on 26 Nov by the FINKI-only plan; compute and storage estimate in [planning/compute_model.py](planning/compute_model.py) (v2 on 28 Nov, from measured tokens)
- [x] Architecture spec ([ARCHITECTURE.md](ARCHITECTURE.md))

## 1. Blockers

- [x] FINKI-only model line-up researched (26 Nov); request drafted in [docs/requests/finki-gpu-request.md](docs/requests/finki-gpu-request.md)
- [x] PLAN.md and ARCHITECTURE.md for open models on FINKI GPUs, marked **proposed, not confirmed** (26 Nov); v4/v3 with the laptop measurements (28 Nov)
- [x] **(you)** First request sent; FINKI answered 28 Nov: the GPUs are busy, something may free up Mon 30 Nov
- [x] Follow-up written (Part C of the request, 28 Nov): 2× A100 80 GB are enough, 11–29 h of computing in jobs of any length, 200 GB storage (300 GB with BF16 copies)
- [ ] **(you)** Send the follow-up, Mon 30 Nov morning
- [ ] **(you)** FINKI answer: slot dates, job limits, internet and download speed on the login node, vLLM in jobs, Apptainer, storage quota
- [ ] **(you)** Fallback decision if there is no slot, by Wed 2 Dec 18:00 (PLAN.md §11)
- [x] **(you)** Find a Russian reviewer (~10 h); materials confirmed 4 Dec; guide in [docs/russian-review/README.md](docs/russian-review/README.md)
- [x] **(you)** Hugging Face account and token in `.env`; TranslateGemma access granted and CometKiwi licence accepted (both checked with the token, 29 Nov)
- [~] **(you)** Author list (4 authors, placeholders in `paper/main.tex`); Overleaf chosen (29 Nov)
- [ ] Models confirmed by the pilot gates (Fri 4 Dec)
- [ ] ~~Anthropic account with $20 credits~~ not needed (no external AI services)

## 2. Build: step 1, repo and scenario (Thu 26 Nov)

- [x] Git repo initialised, personal identity set for this repo only, remote `origin` added
- [x] `.gitignore` (secrets, venv, logs, model weights), `.env.example`, `README.md`; `.gitattributes` keeps shell scripts in Unix line endings (28 Nov)
- [x] Repo layout from ARCHITECTURE.md §7 (`configs/`, `src/negmt/`, `analysis/`, `infra/`, `tests/`, `paper/`)
- [x] `pyproject.toml` and local virtual environment `.venv`
- [x] `configs/scenario/ostra.yaml`: 6 issues, EN/RU labels (RU to be checked by the reviewer), points, BATNAs
- [x] `src/negmt/scenario.py`: load scenario, utility of a deal, Pareto frontier, Nash point, ZOPA
- [x] `tests/test_scenario.py`: reproduces planning numbers (15,625 deals, 32 Pareto-optimal, split 55/50, max joint 140, Nash 68/72, ZOPA 32.7%)
- [x] First commit (26 Nov), pushed to GitHub as petarpetreski24 (no Claude co-author line; repo-only git identity)

## 3. Build: step 2, protocol and orchestrator with fakes (done 26 Nov)

- [x] `configs/cells.yaml`: A1–A4, B1–B3 (with role swap → 12 variants), C1–C2, persona pairings P1/P2
- [x] `cells.py`: load and sanity-check cells, expand role swaps, build run specs (stable run IDs and seeds, first mover alternates)
- [x] `schemas.py`: run spec, agent output (+ JSON schema for structured outputs), turn record, outcome; `logio.py`: atomic JSONL logs
- [x] `protocol.py`: OPEN / PENDING / DEAL / ILLUSORY / WALK_AWAY / TIMEOUT / ERROR, plus one confirmation reply after the limit
- [x] `channel.py` + `translation/{base,identity,roundtrip,fake}.py`: pass, translate, round-trip, with every case logged
- [x] `llm/{base,fake}.py`: fake negotiator that reads offers from the delivered text; scripted LLM for retry tests
- [x] `agent.py`: context, model call, validation (schema, options, accept rules, message language), up to 2 retries; `langcheck.py`
- [x] `prompts.py`: prompt-builder interface + plain placeholder
- [x] `orchestrator.py`: full negotiation → records, comprehension per turn, outcome scoring, JSONL log
- [x] Tests: end-to-end for all 12 cells × 2 pairings, illusory agreement via corrupting translator, timeout, walk-away, error

## 4. Build: step 3, English materials (done 26 Nov)

- [x] System, turn and retry prompt templates (EN) in `configs/prompts/`, rendered by `TemplatePromptBuilder` (layers: situation + persona + score table + rules; no mention of translation)
- [x] Hawk and Dove personas (EN) in `configs/personas/`
- [x] Role situation briefs (EN) in `configs/roles/`
- [x] Briefing books: 12 documents per country (EN, ~2,300 words, 2 sections each, so 24 sections per country and 48 in total, with IDs like `aldoria/07-world-bank#c2`); `corpus.py` loader and EN/RU alignment check
- [x] Fixes found while translating (27 Nov): two English lines lacked "the" before "Republic of …"; the score table now names each issue's JSON key (`key "filling"`) in both languages, so an agent cannot mix up which number belongs to which issue
- [ ] **(you)** Team review of materials: [configs/roles](configs/roles), [configs/personas](configs/personas), [configs/corpora](configs/corpora), [configs/prompts/system.en.j2](configs/prompts/system.en.j2)

## 5. Build: step 4, model clients (done 26–28 Nov)

- [x] `llm/openai_compat.py`: JSON-schema output (vLLM form and llama.cpp's `json_object` form), model-specific switches (thinking off), seeds, retries with backoff, `<think>` stripping, `models()` to see what a server serves
- [x] `cache.py`: content-addressed response cache (`CachedLLM`), keyed by model, prompts, schema, seed, temperature
- [x] `configs/models.yaml`: proposed FINKI models (not confirmed) with checkpoints and stable served names; laptop stand-ins; `remote-dev` for any hosted API
- [x] ~~`llm/anthropic_client.py` and `budget.py` envelopes~~ dropped (no external AI services)
- [x] Real negotiations against a real model server: 12 on the laptop with llama.cpp (28 Nov)
- [ ] The same against vLLM on FINKI (`smoke-finki.yaml`)

## 6. Build: step 5, retrieval (done 28 Nov)

- [x] `rag.py`: pluggable embedder (BGE-M3 through sentence-transformers, folder from `BGE_M3_PATH`; hashing fallback with no model), vectors cached on disk, top-3 per turn from the agent's own briefing book in its instruction language; wired into the runner (`retrieval: {embedder: …}`)
- [x] Sections already shown to an agent are left out (the smoke run had 43% repeats)
- [x] BGE-M3 on the laptop CPU: cross-language retrieval works (an English query finds the right Russian section and vice versa)
- [x] Tests: relevant section in EN and RU, cache reused, one retriever per role and language, no section shown twice

## 7. Build: step 6, translation (done 29 Nov)

- [x] `translation/identity.py`, `roundtrip.py` (done in step 2)
- [x] `translation/nllb.py` + `infra/mt_service.py`: HTTP service, sentence splitting, language codes, retries, `/health` reporting the model; same service on the laptop (600M) and FINKI (3.3B)
- [x] `translation/openai_mt.py`: any OpenAI-compatible model as translator; Hy-MT2's own "Default Translation" prompt from its model card (checked 29 Nov; it differs from the older Hunyuan-MT prompt we had)
- [x] Number-and-unit check on every translated message (`numbers_missing`, `numbers_extra`): number + unit (volume, money, percent, years) in both languages, digits, words and compound adjectives. On the smoke logs: 17 of 48 translations flagged, all real errors; the first digits-only version had 11 false alarms out of 12 and missed every unit error
- [x] NLLB tested on laptop CPU: 5–8 s per message alone, ~30 s next to the chat model. The trap appeared at once: "acknowledge … historical use" and "recognize … historical rights" both became «признать»; "release" became «освобождение» instead of «попуск»
- [x] TranslateGemma 27B client (`translation/translategemma.py`): prompt rendered with the checkpoint's own chat template and sent as a completion (or structured content through the chat API); also usable as MT2
- [x] Back-translation command (`python -m negmt.backtranslate`): never the forward system, chrF + number check, optional CometKiwi (`qe.py`), resumable. Laptop trial: brings back the name errors ("Aldour", "Odlori")
- [x] Translator comparison for gate G8 (`python -m negmt.mtcompare`): sampled A1/A2 messages in both directions, number errors, CometKiwi, statement-formula probe (`configs/mt_probe.yaml`), verdict. Laptop trial (stand-ins): both NLLB-600M and the 4B chat model turned "acknowledges" (formula 1) into «признаёт» (formula 0)
- [x] Laptop check (29 Nov; Tencent's 7B Q4_K_M GGUF on llama.cpp b12831, which loaded it despite the card's warning; 10 smoke messages per system, statement-formula probe, CometKiwi): Hy-MT2 changed a number or unit in 1 of 5 English messages, NLLB-600M in 4 of 5, the 4B chat model in 2 of 5; none in Russian→English. CometKiwi barely separated them (0.81–0.85) and did not penalise the unit errors, so the number check and the judge stay necessary. Every system, Hy-MT2 included, rendered "acknowledges" (formula 1) as «признаёт» (formula 0), and «констатирует» came back as "notes" or "states". Results: `analysis/out/g8-laptop/` (not committed); stand-ins only, too few messages to compare quality
- [x] **Chat templates, checked 29 Nov with each checkpoint's real tokenizer files:** Qwen3.8-27B-FP8 takes a system message and, with `enable_thinking: false`, inserts an empty `<think></think>` block; Gemma 4 31B (Red Hat FP8) has its own system turn and an empty thought channel with thinking off (its default); TranslateGemma's template renders Google's instruction ("You are a professional English (en) to Russian (ru) translator ...") from the `en` / `ru` codes, and the client now drops the template's `<bos>` because vLLM adds its own; Hy-MT2-7B is `HunYuanDenseV1ForCausalLM` with no custom code (test: `test_translategemma_template_when_the_tokenizer_is_on_disk`)
- [x] CometKiwi tested offline on the laptop (separate environment `.venv-qe`, because unbabel-comet pins older numpy/pandas; `COMETKIWI_ENCODER` points it at a local copy of `microsoft/infoxlm-large`'s tokenizer and config, now in `infra/models-finki.txt`). From the main environment, `QE_PYTHON` runs it there

## 8. Russian materials (Sat 28 Nov – Wed 2 Dec)

- [x] Reviewer guide: what to check, glossary, the five statement formulas ([docs/russian-review/README.md](docs/russian-review/README.md))
- [x] Russian drafts (27 Nov): instructions, turn and retry messages, error messages, personas, country briefs, 24 briefing documents, labels (205 segments, ~3,400 words)
- [x] ~~Two independent drafts + diff~~ replaced by a stronger check: a second draft from the same assistant is not independent, and a generic MT draft differs in wording everywhere, so a diff would flag every row. Instead:
  - automatic checks on every segment (numbers, template code, glossary, leftover English, no mention of translation, structure): all pass (re-run 28 Nov with the new number check)
  - machine back-translation with Opus-MT, a system the study does not use: median chrF 66; 3 longer rows flagged for a closer look; it also exposed 5 ambiguous phrasings, now fixed
- [x] Code for Russian: plural endings after numbers, genitive country names, retry messages worded in the instruction language (`errors.py`, `configs/prompts/errors.yaml`)
- [x] Review spreadsheet [docs/russian-review/review-sheet.xlsx](docs/russian-review/review-sheet.xlsx): flags, translator's notes, glossary, example prompt; `python -m negmt.review apply` writes corrections back
- [x] **(you)** Send the guide and the spreadsheet to the reviewer
- [x] **(you)** Russian and English materials confirmed by the team (4 Dec)
- [ ] Apply the corrections, re-run the checks, update the glossary

## 9. Laptop stack and smoke runs (done 28 Nov)

- [x] Stand-ins in the study's roles ([infra/local/README.md](infra/local/README.md)): llama.cpp `llama-server` (official CPU build b12831; the `llama-cpp-python` wheel crashes on this CPU) with Qwen3-4B-Instruct; NLLB-600M service; BGE-M3
- [x] **(you)** Started `llama-server` (running a newly downloaded program was blocked for me)
- [x] Quick smoke run (`smoke-local-llm.yaml`): 5 negotiations (A1, A2, B3 ×2, C2)
- [x] Full smoke run (`smoke-local.yaml`): 7 negotiations (A1, A2, B2 ×2 with NLLB, B3 ×2 with the LLM translator, C1) with BGE-M3
- [x] Results (stand-ins only, never reported): 84 replies, 0 crashes, 0 retries, 100% right language for messages and plans, 0 mentions of translation; 15–29 min per negotiation on CPU; all 12 ended in a walk-away (4-message limit); 4 of 12 were missed deals; misreads concentrated on monitoring (16/72) and the joint statement (19/72); 17 of 48 translations changed a number or unit
- [x] Fixes from them: number-and-unit check; no repeated briefing sections; one progress line per run with time left; `python -m negmt.summary` with the pilot-gate numbers; `_serving-*.json` with the checkpoint behind each name; several negotiators in one experiment
- [x] Measured for planning: prompt tokens with the real tokenizers (system prompt 1,454 EN / 1,770 RU; ~640 / ~835 per turn; longest context ~11k), memory per conversation from the models' configs, checkpoint sizes from Hugging Face → compute model v2

## 10. FINKI setup (first days of access)

- [x] Job script [infra/slurm/serve_models.sbatch](infra/slurm/serve_models.sbatch): 4-GPU and 2-GPU layouts, FP8 negotiators, served names, waits for every server, `--check`, runners in parallel; untested until access
- [x] Job scripts [g8.sbatch](infra/slurm/g8.sbatch) (gate G8 on 2 GPUs, ~1 h) and [analysis.sbatch](infra/slurm/analysis.sbatch) (phase 2 on 2 GPUs); all three activate `$PROJECT/.venv` and pass `bash -n`; untested until access
- [x] Install option `pip install -e ".[finki]"` (runner, NLLB service, BGE-M3, analysis, judge); CometKiwi in its own `.venv-qe`
- [x] Pinned download manifests (157 GB proposed set, 118 GB BF16 fallback) and the resumable [infra/fetch_models.sh](infra/fetch_models.sh) (tested on small files: downloads, reports 404, skips finished files)
- [x] Experiments: [smoke-finki.yaml](configs/experiments/smoke-finki.yaml) 24 runs, [pilot.yaml](configs/experiments/pilot.yaml) 360, [aa-test.yaml](configs/experiments/aa-test.yaml) 40, [main.yaml](configs/experiments/main.yaml) 1,920
- [ ] **(you)** eduVPN + SSH key working
- [ ] Clone the repo and create both environments on the front node: `.venv` (`pip install -e ".[finki]"`) and `.venv-qe` (`pip install torch unbabel-comet`)
- [ ] Download the weights on the login node: `bash infra/fetch_models.sh infra/models-finki.txt $PROJECT/models`
- [ ] Apptainer vLLM image; check that it loads both negotiator architectures and how the text-only flag is spelled
- [ ] FINKI smoke run (`smoke-finki.yaml`): pass if 0 crashes, every reply valid within 2 retries, every message in its dialogue language, 5 opening messages read sensibly
- [x] ~~`infra/tunnel.sh`~~ not needed: the runners run inside the jobs, next to the servers

## 11. Runner (done 26–28 Nov)

- [x] `runner.py`: experiment YAML → grid, up to 48 concurrent negotiations, resume by skipping logged runs, crashes reported without logs, `--dry-run`, `--check`, one or several negotiators per experiment, progress per run
- [x] Recheck (26 Nov) fixed: logs store both system prompts and every turn message; Nash product only for deals above both BATNAs, plus `below_batna`; the confirmation turn no longer says "Message 11 of 10"; cache writes can't collide; runner reads `.env`; ports aligned with `models.yaml`
- [x] Tests: 252 passing in total (29 Nov)

## 12. Pilot and freeze (Thu 3 – Fri 4 Dec)

- [x] Pilot: 360 runs (A1, A2, B1, B2, B3, C1 × P1, P2 × 10 × 2 negotiators) and the A/A test (40), 5 Dec: no crashed run, one error run; findings and fixes in [docs/pilot-report.md](docs/pilot-report.md)
- [x] Translator comparison (gate G8), 5 Dec on the laptop with the hosted Mistral (`python -m negmt.mtcompare`): Mistral is the stronger system (CometKiwi 0.829 vs 0.803; 1 vs 51 of 200 messages with a number or unit error), pass
- [x] Gates G1–G9 from `python -m negmt.summary logs/pilot --aa logs/aa-test` (PLAN.md §14), 5 Dec: G4 failed for Gemma; G7 and G9 failed only through how they were computed, both fixed (report §2)
- [x] G4 failed for Gemma (19/20). After the fixes the models fell on opposite sides, so the walk-away values are set per negotiator model (second calibration with the value check, 5 Dec): Qwen 45 (11/20), Gemma 55 (14/20); `batna_by_model` in `configs/scenario/ostra.yaml`
- [x] Transcripts read in English and Russian: every illusory agreement, the deals below a walk-away value and the value errors (report findings 2, 3, 11)
- [x] Check run of the fixes (`pilot-fixcheck`, 84 runs in A2 and the B cells, 5 Dec): the fixes work. It found a gap in the value check, now fixed, plus two patterns now measured: proposals the proposer would not accept, and Qwen's repeats in Russian (report §5, findings 13–15)
- [x] Confirm the negotiators and MT2; freeze design and analysis plan, git tag `v1.0-frozen` (5 Dec)

## 13. Main runs (Sat 5 – Thu 10 Dec)

- [ ] `main.yaml`: 1,920 runs (960 per negotiator), about 4–11 hours of computing
- [ ] Reruns of crashed runs; error rate reported
- [ ] `python -m negmt.summary logs/main` archived with the logs

## 14. Analysis (Sun 29 Nov – Tue 15 Dec)

- [x] Quick summary (`negmt.summary`): validity, language, outcome rates, missed deals, misreads per issue, number/unit errors, tokens, minutes
- [x] Analysis code (`python -m negmt.analysis`, 29 Nov): outcome metrics, missed deals, lose-lose, concessions and DANS moves, reciprocity, comprehension per issue minus the same-language baseline, RU-home advantage, planned contrasts with Holm, regression models, four figures; tested on the smoke logs and fake negotiations
- [x] Back-translation and CometKiwi code (`negmt.backtranslate`, `negmt.qe`); BERTScore dropped (chrF + CometKiwi + the judge are enough)
- [x] Phase-2 job script `infra/slurm/analysis.sbatch` (2 GPUs): tables, back-translation, CometKiwi, judge, reviewer sheet, second judge, agreement, final report. Not run yet
- [ ] Run it on the main logs
- [x] LLM judge code (`python -m negmt.judge`): guidelines `configs/judge/guidelines.md` with the stand-in errors as examples, schema output, offer extraction, reviewer sheet export/import, Cohen's kappa. Laptop trial with the 4B stand-in (2 messages, 5 min, 12 spans, all parsed): real catches ("30 bcm" → «30 миллиардов метров», Aldoria → «Ольдория», "release" → «освобождение») next to false alarms (it flagged the correct «Вескария»), so the agreement check against the reviewer matters
- [ ] Run the judge (Gemma 4 31B) on the main logs
- [ ] Optional: offer extraction from every message (sender consistency), 2–5 GPU-hours
- [ ] **(you)** Reviewer labels 150 messages (9–14 Dec); second judge (Qwen3.8-27B); Cohen's κ
- [ ] Error→outcome linking: code done (number flags and any label file; missed deals after a misread); run it on the judge's labels
- [ ] Statistics and figures into `paper/`

## 15. Paper (1 – 20 Dec)

- [x] Format checked (29 Nov): official MIPRO LaTeX template from mipro.hr (`MIPRO.cls` on IEEEtran, A4, 6 pages incl. references, no page numbers, abstract ≤ 200 words, IEEE references, all authors unless ≥ 6). Full-paper deadline confirmed on the official AIS page: **21 Dec 2026** (EasyChair's date list says 30 Nov, its header 21 Dec)
- [x] Skeleton in [paper/](paper/README.md) (29 Nov): template files unchanged, `main.tex` with 4-author block, one file per section, Table I and II generated from the configs (`make_tables.py`), Fig. 1 drawn by script (`make_architecture.py`), `check_paper.py` (citations, references, abstract rules, budget, TODOs) and tests; Overleaf zip
- [x] Related work researched (29 Nov): 40 checked references; closest prior work: interaction-language effects in LLM negotiation (EN–KO, EN–Indic, EN/DE/IT), MT between agents in Welfare Diplomacy, English-forced inter-agent communication. None combines native-language agents through MT with a lingua-franca baseline, separate instruction/dialogue language and an error taxonomy linked to outcomes
- [x] Drafted (29 Nov): abstract (164 words, results pending), introduction, related work, framework, design and metrics, limitations
- [ ] Intro, related work, method finalised by Wed 9 Dec (models, MT2 and BATNAs after the pilot)
- [ ] Results and discussion 14–17 Dec; full draft Thu 17 Dec
- [x] Method section states how the Russian materials were produced (drafted 29 Nov; update after the review)
- [ ] OSC lab acknowledgement sentence included (placeholder in `main.tex`)
- [ ] Internal review, trim to 6 pages, template check (18–19 Dec)
- [ ] **(you)** Submit via MIPRO portal, Sun 20 Dec
- [ ] Make repo public, tag release
