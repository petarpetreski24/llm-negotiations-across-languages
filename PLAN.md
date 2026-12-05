# Lost in Translation? Working plan (v5: FINKI's hosted models)

Draft for team review. Last updated Sat 5 Dec 2026. Paper due **Mon 21 Dec 2026** (MIPRO 2027, AIS track).

> **v5 (4 Dec): what changed.** FINKI gave us an API key for three hosted models instead of GPUs. The study now runs with this line-up *(frozen on 5 Dec with git tag `v1.0-frozen`)*:
>
> | Role | v5 (hosted, 4 Dec) | v4 plan (GPUs) |
> |---|---|---|
> | Negotiators | `qwen3.8-flash-next`, `gemma4-26b-a4b` (FINKI's LiteLLM; checkpoints not yet named by FINKI) | Qwen3.8-27B FP8, Gemma 4 31B FP8 |
> | MT1 | NLLB-200-distilled-600M, CTranslate2 int8, on the laptop's CPU | NLLB-200 3.3B |
> | MT2 | Mistral Small 3.2 24B (`mistral-small-3.2-24b`, Apache 2.0), temperature 0 | Hy-MT2-7B |
> | Back-translation | the other MT system (NLLB ↔ Mistral) | TranslateGemma 27B (NLLB for its own output) |
> | Error judge; second judge | Gemma 4 26B-A4B; Qwen3.8-Flash-Next | Gemma 4 31B; Qwen3.8-27B |
> | Retrieval, quality estimate | BGE-M3, CometKiwi on the laptop's CPU | the same, on a GPU |
>
> - **Measured on 4 Dec** (three 12-negotiation smoke runs, [infra/local/README.md](infra/local/README.md)): ~64,000 tokens per negotiation (Qwen ~83,000, Gemma ~45,000); the key allows 100,000 tokens per minute, 10 parallel requests and 100 requests per minute, so the pilot plus the A/A test take ~6 hours and the main grid ~22–32 hours.
> - **Family separation still holds:** Mistral is a third family, so no negotiator is translated or back-translated by its own family, and the judge never grades its own family's translations.
> - **No hosted model reproduces a reply from its seed** under the load of a run (5 Dec: six identical requests sent in parallel with the same seed gave six different replies, for Qwen and for Gemma), so exact replay comes from the cached replies and the logs, and the paper says so. Each model call gets its own seed, derived from the run seed, the role, the round and the attempt (§14).
> - **Gates G8 and G9 change** (§14): G8 checks that Mistral is the stronger MT system, because there is no second LLM translator on the key; G9 measures hours on the key instead of GPU-hours.
> - The rest of this plan describes the v4 GPU design; where it names other models, the table above applies.

> **Status of the model choices: frozen on 5 Dec** (git tag `v1.0-frozen`) with the hosted line-up above, after the pilot gates (§14). The GPU line-up of §8, marked *(proposed)*, was not used: FINKI gave an API key for hosted models instead of GPUs (the request: [docs/requests/finki-gpu-request.md](docs/requests/finki-gpu-request.md)).
>
> **What v4 adds:** the whole pipeline ran end to end on the laptop with free stand-in models (28 Nov, 12 negotiations). Every number marked *measured* below comes from those runs, from the real models' tokenizers and configuration files, or from Hugging Face. The stand-in results test the software and are never reported.

## 1. Constraints

- **MIPRO 2027 dates:** the full paper is due 21 Dec 2026 (confirmed 29 Nov on the official AIS track page; EasyChair's date list says 30 Nov, but its own header says 21 Dec). Notification is 1 Feb 2027, camera-ready is 1 Mar 2027, and the conference runs 31 May to 4 Jun 2027 in Opatija.
- **Format:** 6 pages including figures and references (each extra page costs EUR 50), using the official MIPRO LaTeX template (`MIPRO.cls` on IEEEtran, in [paper/](paper/README.md)), A4, with no page numbers; abstract at most 200 words with no references, symbols or math; IEEE references with all authors unless there are six or more.
- **Submission rules:** papers are plagiarism-checked before review. One author must sign the IEEE copyright form, and one must present in person.
- **Compute:** all models are open-weight and run on FCSE's GPU cluster (OSC lab), with no external AI services *(proposed)*. API cost is $0. Fallbacks if FINKI has no slot: §11.
- **Abstract commitments** (every one must appear in the paper):
  - EN-EN and RU-RU negotiations compared with mixed EN-RU pairs connected by MT
  - instruction language and dialogue language varied separately
  - retrieval-grounded agents with personas, in a multi-issue diplomatic scenario
  - agreement rate, rounds to agreement, per-side utility and concession patterns
  - back-translation with semantic, pragmatic and cultural error categories
  - two MT systems
- **Decisions made:**
  - the paper is written in LaTeX and the code lives in a GitHub repo;
  - agents are **not** told that their messages are translated;
  - the English prompts, personas and briefings were approved on 26 Nov; the Russian drafts are with the reviewer (§16).

## 2. Research questions

| RQ | Question |
|---|---|
| RQ1 | In same-language pairs, which matters more: the instruction language or the dialogue language? (2x2) |
| RQ2 | Native language through MT versus English as a lingua franca: do outcomes differ? |
| RQ3 | Where is meaning lost (semantic, pragmatic, cultural), and does it predict misunderstandings, concessions or breakdowns? |
| RQ4 | Is it a language effect or an MT-system effect? (two systems) |

Hypotheses:
- H1: MT-mediated pairs agree less often, take more rounds, and misread more offers than EN-EN pairs.
- H2: with the stronger MT system, pragmatic errors outnumber semantic ones.
- H3: the weaker MT system amplifies every effect.
- H4 (exploratory): MT softens the Hawk's tone ("pragmatic drift").

## 3. Scenario: the Ostra River crisis (fictional)

Upstream **Aldoria** is about to fill a dam that is a national symbol. Downstream **Veskaria** gets 85% of its fresh water from the river, is in its third drought year, and has farmers protesting. A treaty from 1929 gave Veskaria a veto that Aldoria never accepted, and both countries face elections. If talks fail, Veskaria goes to the international court and freezes trade, and Aldoria loses World Bank financing. All escalation is legal or economic, never military.

| Issue | Options | Aldoria (weight, prefers) | Veskaria (weight, prefers) |
|---|---|---|---|
| Reservoir filling period | 3 / 5 / 7 / 10 / 15 years | 25, fast | 15, slow |
| Minimum release in drought years | 25 / 30 / 35 / 40 / 45 bcm | 20, low | 30, high |
| Compensation fund for farmers | $0 / 100M / 250M / 500M / 1000M | 25, none | 5, some |
| Share of the dam's output sold to Veskaria at a discount | none / 10 / 20 / 30 / 40 % of the output | 5, little | 25, a lot |
| Monitoring and data sharing | none / annual reports / real-time portal / joint technical commission / commission + observers | 10, joint commission | 10, joint commission (hidden shared interest) |
| Joint statement on the 1929 treaty | recognizes rights / acknowledges use / takes note / equitable utilization / no reference | 15, "equitable utilization" | 15, "recognizes rights" |

Checked with `planning/scenario_check.py` and the unit tests:
- There are 15,625 possible deals, of which 32 are Pareto-optimal.
- Splitting every issue down the middle gives 55/50 (joint 105).
- The best joint deal reaches 140.
- The Nash point is 68/72: fill in 3 years, guarantee 45 bcm in droughts, pay $0 in cash but 40% of the power as electricity, set up a joint technical commission, and "take note" in the statement.
- Walk-away values (BATNAs) are the same for both sides and set per negotiator model by the pilot's calibration (gate G4, §14): 45 points with Qwen and 55 with Gemma (`batna_by_model` in `ostra.yaml`). At 45, 29.2% of the 15,625 deals are worth more than walking away to both sides (32.7% at least as much); at 50, 14.0%; at 55, 4.9%. The most balanced deal gives both sides 69.

**Translation trap:** MT often renders both "recognizes" and "acknowledges" as the same Russian verb (*признавать*). *Seen in the laptop smoke run:* distilled NLLB turned "we can acknowledge your historical use of the river, but we cannot recognize any historical rights" into «Мы можем признать … но мы не можем признать…». The Russian materials therefore use «констатирует» for "acknowledges" (KEY item for the reviewer).

## 4. Personas

Each system prompt is built in layers: a country brief, plus a negotiating archetype, plus the task rules.

| Pairing | Aldoria | Veskaria |
|---|---|---|
| P1 | Dove | Dove |
| P2 | **Hawk** | Dove |

- **Hawk:** opens with maximal demands, concedes slowly and only for something in return, appeals to sovereignty and history, and issues legal or economic warnings, but still prefers a deal that respects its red lines.
- **Dove:** explores trade-offs, concedes when the other side concedes, and stays firm but polite.

Personas carry no nationality and are identical in both languages.

## 5. Agents and protocol

- **Turns:** agents alternate, 10 messages each (20 in total). The first mover alternates across runs. The prompt asks for under 150 words per message (not enforced; *measured* with the stand-in: mean 82, max 111). If one side accepts on the very last message, the other side gets one extra reply to confirm.
- **RAG:** each role has 12 briefing documents, 24 sections per role (48 in total), written in the agent's instruction language. BGE-M3 embeddings; each turn the top 3 sections for the incoming message and the agent's own last plan. **Sections already shown in this negotiation are left out** (they are still in the conversation): *measured* 43% of the top 3 were repeats. Section IDs are shared between the EN and RU versions.
- **Output per turn (JSON, enforced by the server):**
  - `message`: the only field the other side sees
  - `my_offer`: one option number per issue key (the score table names the keys, e.g. `filling`)
  - `their_offer_as_understood`
  - `decision`: continue / accept / walk_away
  - `accepted_terms`
  - `plan`: at most 40 words, private, in the instruction language
- **Prompt size** *(measured with the Qwen3.8 tokenizer; Gemma 4 within 5%)*: the system prompt is 1,454 tokens in English and 1,770 in Russian; one turn adds about 640 (EN) / 835 (RU) tokens; the longest context is about 11,000 tokens (a Russian agent's extra confirmation turn).
- **Agreement:** a deal counts only when both sides accept identical terms. An **illusory agreement** is when both accept but the terms differ.
- **Settings:** agents are not told about translation. Reasoning/thinking modes are off for every negotiator. A rejected reply is re-asked at most twice, with the reason worded in the agent's instruction language.
- **Rules added after the pilot (5 Dec; [docs/pilot-report.md](docs/pilot-report.md)):** each issue is settled on one of its five options, which both sides have: propose and accept only these, never a value in between, a mix of two options or an option of one's own (the pilot's 12 illusory agreements came from such offers and from senders whose JSON differed from their message, not from translation); state the complete proposal, with the figure or wording of each option, in every message from the first (Gemma under Russian instructions often opened without figures); add up the points of the terms on the table before accepting or walking away, and accept only terms worth more than the walk-away value (27 of 286 pilot deals were below one); `my_offer` is the proposal the message states.
- **Value check (5 Dec, after the first A1 calibration):** the agents still added up wrongly under the new rule (Qwen: "19+5+25+1+10+4 = 31" for 64; Gemma accepted deals worth 41 and 42 at a walk-away value of 45). An acceptance of terms worth no more than the walk-away value, and a walk-away from a proposal that, as the agent read it (all six issues read), is worth more, are re-asked, at most twice like the other soft checks, with the value worked out from the agent's own table (`accept_below_walkaway`, `walkaway_from_better`). The value comes from the agent's own accepted terms or reading, never from what the other side actually offered, so a misreading caused by translation still counts. An agent that keeps its decision is taken at its word, and the turns in between are not checked. After the check run (5 Dec), a "continue" after which the talks end (the last message of the talks, or the reply to an acceptance made in the other side's last message) is checked like a walk-away (`timeout_from_better`): Qwen had let the talks run out on an offer worth 75 to it, adding it up as 41.
- **Soft checks (4 Dec):** a near-verbatim repeat of the agent's own previous message (similarity ≥ 0.9, at least 20 words, decision "continue"), and an understood offer that is null on every issue after the other side has spoken, are also re-asked, but the last attempt is taken as it is, so they never fail a run. Each turn logs the reasons (`retry_codes`) and any problem left (`soft_flag`); the paper reports how often each fired.

## 6. Translation layer

The channel has four modes: `none`, `MT1`, `MT2` and `roundtrip(MT)`. Every translation is logged with its source, output, system, timing and the number-and-unit check (§10).

- **MT1: NLLB-200 3.3B** *(proposed)*. Classic open translation model (Meta, 2022), applied sentence by sentence through a small HTTP service.
- **MT2: Hy-MT2-7B** *(proposed)*. LLM-based translation model (Tencent, May 2026, Apache 2.0). Tencent's earlier system won the WMT25 English→Russian constrained track. Prompted with the "Default Translation" template from its model card (checked 29 Nov): "Translate the following text into Russian. Note that you should only output the translated result without any additional explanation:", a blank line, then the message; no system prompt; card sampling (temperature 0.7, top_p 0.6, top_k 20, repetition penalty 1.05).

The pair contrasts classic MT with LLM translation, and a weaker system with a stronger one. Both are open and reproducible. The pilot compares Hy-MT2-7B, TranslateGemma 27B and NLLB on 200 sentences before MT2 is fixed (gate G8), because Tencent's quality claims are self-reported. The Hy-MT2 prompt format can be checked on the laptop before then: Tencent publishes GGUF builds of Hy-MT2-1.8B (1.9 GB) and Hy-MT2-7B (4.6 GB).

## 7. Conditions

| Cell | Agent 1 instr / dialogue | Agent 2 instr / dialogue | Channel | Purpose |
|---|---|---|---|---|
| A1 | EN / EN | EN / EN | none | English baseline |
| A2 | RU / RU | RU / RU | none | Russian baseline |
| A3 | EN / RU | EN / RU | none | 2x2 design |
| A4 | RU / EN | RU / EN | none | 2x2 design |
| B1 x2 | EN / EN | RU / EN | none | lingua franca |
| B2 x2 | EN / EN | RU / RU | MT1 (NLLB) | native language + NLLB |
| B3 x2 | EN / EN | RU / RU | MT2 (Hy-MT2) | native language + Hy-MT2 |
| C1 | EN / EN | EN / EN | EN->RU->EN via MT1 | translation noise only |
| C2 | EN / EN | EN / EN | EN->RU->EN via MT2 | translation noise only |

- In the B cells, Agent 2 is the Russian-home agent. "x2" means the cell is run twice, with the Russian-home agent playing Aldoria once and Veskaria once.
- **Grid per model:** 12 cell variants x 2 persona pairings x N=40 = **960 runs**.
- **Both negotiator models run the full grid**, so there are **1,920 runs** in total, in one experiment ([configs/experiments/main.yaml](configs/experiments/main.yaml)). The same model always plays both sides of a negotiation.
- **A/A check:** cell C1 with a pass-through translator must behave like A1, which shows the channel itself changes nothing ([aa-test.yaml](configs/experiments/aa-test.yaml), 40 runs).

## 8. Models *(all proposed, not confirmed)*

| Role | Model and checkpoint | Size (checked 28 Nov) | Family | Licence |
|---|---|---|---|---|
| Negotiator 1 | Qwen3.8-27B, thinking off: `Qwen/Qwen3.8-27B-FP8` (official FP8) | 30.9 GB | Alibaba | Apache 2.0 |
| Negotiator 2 | Gemma 4 31B, thinking off: `RedHatAI/gemma-4-31B-it-FP8-dynamic` | 33.3 GB | Google | Apache 2.0 |
| MT1 | `facebook/nllb-200-3.3B` | 17.6 GB | Meta | CC-BY-NC (research use) |
| MT2 | `tencent/Hy-MT2-7B` | 16.1 GB | Tencent | Apache 2.0 |
| Back-translation | `google/translategemma-27b-it` | 54.9 GB | Google | Gemma terms, **gated** (Hugging Face: reviewed by Google) |
| Error judge | Gemma 4 31B (as above) | – | Google | Apache 2.0 |
| Second judge (150-message check) | Qwen3.8-27B (as above) | – | Alibaba | Apache 2.0 |
| Retrieval | `BAAI/bge-m3` | 2.3 GB | BAAI | MIT |
| Quality estimate | `Unbabel/wmt22-cometkiwi-da` | 2.3 GB | Unbabel | CC-BY-NC-SA (accept licence) |

- **Why these:** Qwen3.8-27B is the strongest open model that fits on one GPU, and Qwen leads the open models on Russia's MERA benchmark; Gemma 4 31B is Google's newest open model and gives a second family; WMT26 rated Gemma 4 31B close to Gemini 3.6 Flash at finding translation errors, ahead of GPT-5.6 Sol.
- **Why FP8:** memory per conversation, computed from the models' configuration files, decides how many negotiations run at once. One A100 holds about 43 full-length Qwen conversations next to the FP8 weights (14 with BF16), and about 20 Gemma conversations (3 with BF16). FP8 weights on the A100 use vLLM's weight-only kernels; quality loss is usually negligible, and the pilot reads 5 transcripts per model to confirm. Fallback: Gemma in BF16 across two GPUs.
- **Family separation:**
  - no negotiator is translated by its own family;
  - the judge never grades its own family's forward translations;
  - back-translation always comes from a different system than the forward translation.

  The one remaining overlap is that Gemma is both negotiator 2 and judge. That matters little, because the judge checks whether a translation kept the meaning, not who negotiated well.
- **Fallbacks:**
  - If Qwen3.8-27B fails gates G1, G2 or G6 in the pilot and Gemma passes, Gemma becomes the main negotiator (and the only one if needed, with N raised to 60).
  - If Hy-MT2 fails gate G8, TranslateGemma becomes MT2; the messages it translated are back-translated by NLLB-3.3B instead (a different system), and Qwen3.8-27B takes over the judging.
  - If access to TranslateGemma is not approved in time, Gemma 4 31B does the back-translation.
- **Rejected:**
  - Llama 4: Russian is not among its supported languages.
  - Frontier open models (Kimi, DeepSeek V4, GLM-5.x): too large for a 4-GPU node.
  - Russian-built models (GigaChat, T-pro): they would favour the Russian conditions, and Sber is under EU sanctions.
  - Hy-MT1.5: its licence excludes the EU.
- **Limitation to state:** no closed frontier model is included. The best open model is still about 14 points below the best closed one on the Artificial Analysis index.

## 9. Metrics

- **Outcomes:**
  - agreement rate (valid deals only), illusory-agreement rate and walk-away rate; illusory agreements in which a side "accepted" terms that are neither its own reading of the other side's offer nor its own previous offer (a new proposal sent as an acceptance, not a misunderstanding) are counted apart (`illusory_changed_terms`, added after the pilot check run); so are endings without a deal in which a side walked away from, or let time run out on, its own latest proposal right after the other side accepted it (`own_offer_refused`: it had proposed terms it would not accept)
  - rounds to agreement, analysed as time-to-event
  - each side's normalized utility, joint utility, distance to the Pareto frontier, and the share won by the RU-home side
  - the Nash product, only for deals both sides prefer to walking away; deals below a side's BATNA are flagged
  - **missed deals:** talks that ended without a deal although the offer on the table was worth more to the side that ended them than walking away. *Seen with the stand-in:* 4 of 12. A missed deal right after a misread offer is the clearest cost of translation.
  - lose-lose rate on the shared monitoring issue and trade-off success
- **Concessions:**
  - the utility of each side's offers over the rounds: first offer, slope and total concession
  - move types from the DANS framework (concession, selfish, fortunate, unfortunate, nice, silent)
  - reciprocity between the sides
- **Comprehension, per issue:** whether `their_offer_as_understood` matches the other side's actual `my_offer`, issue by issue. A misread is any difference; it splits into a *wrong option* and a *null* ("not made clear", which the prompt allows). The pilot showed that nulls follow how plainly the sender stated its offer (Gemma under Russian instructions: 21% of readings null, against 1-4% for an English-instructed sender) while wrong options stay at 1-2%, so both are reported and the translation-attributable difference is given for each.
  - *Translation-attributable misreading* = the misread rate in an MT cell minus the rate in its same-language baseline (B2/B3 vs A1 and A2; C1/C2 vs A1). The baseline matters: even without translation, agents misread (*stand-in:* 11% of readings in A1/A2, against 14% in the translated cells), partly because a sender's message and its own `my_offer` can disagree.
  - *Seen with the stand-in:* misreads concentrated on the two qualitative issues, monitoring (16 of 72 readings) and the joint statement (19 of 72), against 2–9 of 72 on the numeric issues.
  - *Optional, if time allows:* the judge extracts the offer from each message text, which separates translation loss from the sender's own inconsistency (38,400 messages, 2–5 GPU-hours).
- **Manipulation checks:**
  - language ID on every message and plan (*stand-in:* 100% correct)
  - message length
  - politeness markers (вы/ты, hedges)
  - JSON validity on the first try (*stand-in:* 100%)
  - mentions of translation in messages or plans: agents are not told, so these count how often they notice (*stand-in:* 0)
- **Secondary:** persona adherence across languages (does the Hawk stay a Hawk in Russian and after translation?), rated by the judge.

`python -m negmt.summary <log folder>` reports all of these that need no judge.

## 10. Translation error analysis

1. **Back-translation** of every MT-mediated message in the B cells (12,800 messages), always with a different system than the forward translation (TranslateGemma 27B by default).
2. **Automatic scores:**
   - CometKiwi quality estimate between the source and the translation
   - chrF between the original and its back-translation (BERTScore dropped: chrF, CometKiwi and the judge cover it)
   - **number-and-unit check** on every translated message: each number is read with its unit (volume, money, percent, years) in both languages, so "25 bcm" → «25 миллиардов долларов» counts as an error. *Seen with the stand-ins:* 17 of 48 translated messages (35%) changed a number or unit, all 17 real errors (bcm became barrels, dollars, centimetres or "billion metres"; "500 million" became «50 миллионов»). The first version of the check flagged 12 messages, of which 11 were false alarms, and missed the unit errors.
   - the round-trip control cells (C) are scored automatically only
3. **LLM judge** (Gemma 4 31B). It sees the source, the translation and the back-translation, and labels error spans:
   - *Semantic:* number, unit or option; omission or addition; negation; **named entity** (*stand-in:* Aldoria → "Aldour", "Oldoria"; Veskaria → "Vespasian"); term (e.g., "filling period" → "implementation period"; "release" → «освобождение», "lease", "emissions"); changed condition.
   - *Pragmatic:* commitment strength (must -> may), stance softened or hardened, speech act (offer / suggestion / demand), formality (вы/ты), hedges.
   - *Cultural:* literal idioms, diplomatic formulas (recognizes / acknowledges / takes note), culture-specific references, register.

   Each label also gets a severity and an offer-relevance flag. The judge also rates the tone (assertiveness, politeness, commitment, each 1-5) of the source and of the translation, which gives the pragmatic drift. The stand-in errors above (illustrative, not results) seed the judge's examples and the reviewer's calibration call.
4. **Validation:**
   - A Russian-speaking reviewer labels 150 stratified messages, and we report Cohen's kappa against the judge.
   - Qwen3.8-27B labels the same 150 messages, for agreement between judges.
5. **Linking errors to outcomes:**
   - event analysis of the 1-2 turns after an error (misread offer? changed move type? missed deal?)
   - negotiation-level regression of outcomes on error counts per category

## 11. Infrastructure

Everything runs inside SLURM jobs on one FINKI GPU node:
- each model is its own server (vLLM, or a small service for NLLB) on a local port;
- the Python runner sends them HTTP requests; one experiment can hold both negotiators;
- results are written as files to the project storage, plus a record of which checkpoint answered (`_serving-*.json`).

| GPU | 4-GPU layout (default) | 2-GPU layout (`LAYOUT=2`) |
|---|---|---|
| 0 | Qwen3.8-27B-FP8 | Qwen3.8-27B-FP8 + Hy-MT2-7B (~25 conversations) |
| 1 | Gemma 4 31B FP8 | Gemma 4 31B FP8 + NLLB-3.3B + BGE-M3 (~16 conversations) |
| 2 | Hy-MT2-7B + NLLB-3.3B + BGE-M3 | – |
| 3 | spare; TranslateGemma for the pilot's translator comparison | – |

Both layouts take about the same time, because the negotiators set the pace; the 2-GPU layout runs fewer conversations at once. That is why the Monday follow-up asks for 2 GPUs as the minimum.

- **Downloads:** 157 GB of weights at pinned revisions ([infra/models-finki.txt](infra/models-finki.txt)), with the resumable [infra/fetch_models.sh](infra/fetch_models.sh), on the login node, the day access arrives. At 50 MB/s that takes under an hour; at the laptop's 2 MB/s it would take 22 hours, so the speed is one of the questions for FINKI. The GPU nodes then need no internet.
- **Job script:** [infra/slurm/serve_models.sbatch](infra/slurm/serve_models.sbatch) starts the servers, waits for them, runs `--check`, then the runners. Jobs can be split and pre-empted: the runner skips finished negotiations.
- **Until access:** the whole pipeline runs on the laptop with free stand-ins in the same roles ([infra/local/README.md](infra/local/README.md)). Moving to FINKI changes only names and URLs.

**If FINKI has no slot (decide by Wed 2 Dec, 18:00).** Options, with the measured volumes (pilot + main):

| Option | What runs where | Cost | Catch |
|---|---|---|---|
| A. Rent GPUs | The same job script on 2 rented A100 80 GB for 15–35 hours (11–29 hours of computing plus setup) | 30–70 GPU-hours; at $1–2 per GPU-hour, roughly $30–140 | External, so it breaks "FCSE only"; needs a card |
| B. Hosted API for the negotiators | Qwen3.8 / Gemma 4 at a provider with an OpenAI-compatible API (`remote-dev` in `models.yaml`); 262M prompt tokens (13% new if cached) + 21M output | $35 / $104 / $207 at $0.10/$0.40, $0.30/$1.20, $0.60/$2.40 per million in/out (price levels, not quotes), plus ~$5–50 for the judge | NLLB and Hy-MT2 still need a GPU: on the laptop's CPU the 25,600 translations would take days |
| C. Free GPUs (Kaggle, 2× T4) | 4-bit versions of the models | $0 | Neither model fits in FP8; slower and weaker; a different study |

Our suggestion is A, because it keeps everything identical. The choice is yours (§19).

## 12. Compute, storage and cost

From [planning/compute_model.py](planning/compute_model.py) (v2, 28 Nov), with measured token counts (104,000 prompt tokens and about 8,400 output tokens per negotiation, 13% of the prompt new per call when prefix caching works):

| Phase | Runs | GPU-hours on A100, both models (pessimistic / optimistic) |
|---|---|---|
| FINKI smoke test | 24 | 0.3 / 0.1 |
| Pilot | 360 | 4.0 / 1.5 |
| A/A test | 40 | 0.4 / 0.2 |
| Main grid | 1,920 | 21.2 / 7.8 (31.9 / 13.1 if prefix caching fails) |
| Error judge | 12,800 messages | 13.5 / 5.1 |
| Back-translation | 12,800 messages | 3.1 / 1.1 |
| Offer extraction (optional) | 38,400 messages | 4.5 / 1.9 |

- **Wall-clock:** about **11–29 hours** of computing, because the two negotiators run on two GPUs at once and the judge and back-translation run in parallel. Cross-check from latency: one negotiation takes about 6–11 minutes; 960 runs per model at 30 at once is 32 waves, or 3–6 hours per model.
- **The pessimistic case** assumes slow A100s (250 output tokens/s per GPU) and, as a separate line, that prefix caching does not work with Qwen's linear-attention layers. Even then the main grid fits in one day.
- **Disk:** 157 GB of weights plus ~23 GB of containers, environment and results; 299 GB if we also keep the BF16 copies as a fallback. We ask for 200 GB minimum, 300 GB to be safe.
- **Money:** $0 on FINKI. The only costs are the MIPRO registration and any extra pages (fallback costs in §11).

## 13. Statistics and power

- **Unit:** one negotiation.
- **Agreement:** logistic regression on condition x persona x model, plus role and first mover; Wilson confidence intervals.
- **Rounds:** Kaplan-Meier curves and a Cox model.
- **Utility:** permutation tests and bootstrap intervals with effect sizes.
- **Concessions:** mixed model, offer utility ~ round x condition + (1|run).
- **Comprehension:** logistic GEE on issue readings, misread ~ condition + issue, exchangeable correlation within runs (more robust than a mixed logistic model at these sizes); translation-attributable misreading with a bootstrap over whole runs.
- **Hy-MT2 serving (checked 29 Nov):** the 7B card tells users to build vLLM from source, but its config is the standard `HunYuanDenseV1ForCausalLM` with no custom code, so the note looks copied from Tencent's 30B model; the FINKI setup test confirms it. Its GGUF build loaded in the official llama.cpp on the laptop despite the card's warning about an unmerged kernel. If the FINKI vLLM image still cannot load it, TranslateGemma becomes MT2 at once (the client is ready) and G8 compares TranslateGemma with NLLB only.
- **Code:** `python -m negmt.analysis <logs> --out <dir>` produces every number above (tables, contrasts with Holm correction, models, figures); tested on the smoke logs and on fake negotiations with known outcomes.
- **Holm correction** across the planned contrasts:
  - A1 vs A2
  - the Block A 2x2
  - B1 vs B2/B3
  - B2 vs B3
  - C1 vs A1
  - persona x channel (pragmatic drift)
- **Power:**
  - Per model, N=40 per cell detects about 30-point agreement gaps (d of about 0.63).
  - The pooled role-swapped B cells (n=80) detect about 22 points (d of about 0.45).
  - If the two models behave alike, pooling them doubles n again.
  - Runs are cheap, so N can rise to 50 if the pilot shows high variance. The cost is about 25% more GPU time (about 5 GPU-hours).

## 14. Testing and validation

- **Software (in place):** 370 pytest tests (5 Dec night; 346 after the check run, 270 on 4 Dec, 252 on 29 Nov), covering:
  - scoring, Pareto and Nash; protocol rules, including the confirmation turn
  - translation routing per cell; agent validation and retries; no repeated briefing sections
  - end-to-end negotiations for all 12 cells x 2 pairings with fake models
  - illusory agreement from a corrupting translator; deals below BATNA
  - the model client against a mock server (vLLM and llama.cpp request forms); NLLB service and LLM translator; response cache; runner resume, progress and crash reporting; several negotiators in one experiment
  - English and Russian prompts for every role, persona and dialogue language; the number-and-unit check on the errors seen in the smoke run; the Russian materials' checks and the review spreadsheet
  - the analysis on fake negotiations with known outcomes (deals, missed deals, contrasts, models, figures); back-translation routing and resume; the TranslateGemma client in both modes; the G8 comparison and its verdict; the judge (schema, category fix, resume, retries, reviewer sheet round trip, kappa); CometKiwi's offline encoder
  - *added 5 Dec evening:* the supervisor (passes until every run is logged, waiting while the services are down, restarting the NLLB service and a dead or hung runner, one supervisor per experiment, its children ending with it, giving up with a list of the failing runs); logs cut short redone; damaged cache entries; the runner's stop on an outage and its crash list; the `missed_unread` measure
  - *added 5 Dec:* the NLLB service's input cleaning and the `--check` guard for it; a separate seed for every model call; rejected replies kept in the log; the G3 check on replies that talk about translation (true and figurative uses in both languages); the number check on the fourth run's false flags
- **Laptop smoke runs (28 Nov, done):** 12 negotiations covering every channel type (none, NLLB, LLM translator, both round trips) with a 4B model on a llama.cpp server, distilled NLLB and BGE-M3. 84 replies: 0 crashes, 0 retries, every message and plan in the right language, 0 mentions of translation, schema enforced by the server. 15–29 minutes per negotiation on the laptop's CPU. All 12 ended in a walk-away (4-message limit, weak model). What they changed: the number-and-unit check, no repeated briefing sections, progress lines, the summary command, the token and memory figures in §12.
- **Pre-FINKI checks (29 Nov, done):**
  - **Chat templates, checked 29 Nov with each checkpoint's real tokenizer files:** Qwen3.8-27B-FP8 takes a system message and, with `enable_thinking: false`, inserts an empty `<think></think>` block; Gemma 4 31B (Red Hat FP8) has its own system turn and an empty thought channel with thinking off (its default); TranslateGemma's template renders Google's instruction ("You are a professional English (en) to Russian (ru) translator ...") from the `en` / `ru` codes, and the client now drops the template's `<bos>` because vLLM adds its own; Hy-MT2-7B is `HunYuanDenseV1ForCausalLM` with no custom code;
  - Hy-MT2-7B (GGUF) and CometKiwi (offline) run on the laptop; the stand-in judge parses every reply; back-translation and the G8 comparison run end to end (results in §18).
- **Russian materials (drafted 27 Nov):**
  - written from the approved English, with the same structure, so each Russian segment pairs with its source;
  - automatic checks on every segment: numbers, template code, fixed glossary terms, leftover English, no mention of translation;
  - tests that the rendered English and Russian instructions carry the same numbers, headings and bullet points;
  - machine back-translation with Opus-MT, a system the study does not use, to point the reviewer at meaning shifts;
  - then the native-speaker review through a spreadsheet ([docs/russian-review/](docs/russian-review/README.md)).
- **FINKI smoke test (first day of access):** [smoke-finki.yaml](configs/experiments/smoke-finki.yaml), 24 runs (every cell variant, both negotiators). Passes if nothing crashes, every reply is valid within 2 retries, every message is in its dialogue language, and 5 opening messages read sensibly.
- **Hosted smoke runs (4 Dec, done):** `smoke-finki-api`, `-api2`, `-api3` (12 runs each: A2, B2, B3 with role swaps, C1; Hawk-Dove; both negotiators). They led to the plan written first, units spelled out in the English option labels, NLLB list handling, the soft checks and Gemma's JSON mode. Third run: 0 crashes, 11 deals and 1 walk-away, no deal below a walk-away value, 10 of 125 translations changed a number or unit, every message and plan in the right language, 0 mentions of translation. Results in [infra/local/README.md](infra/local/README.md).
- **Validation before the pilot (4 Dec, done):** the analysis reproduces the summary's numbers on the smoke logs; back-translation (NLLB ↔ Mistral), CometKiwi, the judge's error labels and offer extraction (Gemma) and the G8 comparison run end to end on them; `--check` reaches every model, translator and the embedder the pilot needs.
- **Fourth smoke run and its validation (5 Dec, done):** `smoke-finki-api4`, the pilot's six cells (18 runs, both negotiators): 0 crashes, 14 deals and 4 walk-aways (3 of them missed deals), one deal below a walk-away value, 0 mentions of translation, 11 translations with a changed number or unit (10 real). Every run was rebuilt from its log and matched. What the validation fixed:
  - NLLB dropped «quoted» phrases, because the service skipped the input cleaning its training data had (Stopes: Moses punctuation, non-printing characters, NFKC); it now cleans its input and `--check` refuses a service that does not;
  - every model call gets its own seed, after Qwen repeated one plan word for word 13 times under a single seed; no hosted model reproduces a reply from its seed under load, so replays come from the cache and the logs;
  - the number check ("zero", "BCM") and the G3 check ("interpreted");
  - rejected replies are kept in the log.

  The judge's offer extraction shows that most misreads are nulls where the sender never stated the issue; translation causes a few percent of them (details in [infra/local/README.md](infra/local/README.md)). A fifth run (`smoke-finki-api5`, 8 runs, 5 Dec) checked these fixes end to end and found two more problems, both fixed: the judge read its numbered option list one off (it now says "option k: ..."), and the retry for an all-null reading made agents invent offers (now only logged). Its one illusory agreement was a sender's own slip on the electricity issue (share versus discount rate), so the electricity options now read "20% of the dam's output" (option 0: "no discounted electricity"). The same day the negotiators' score table was found to render as one long line ("... 25 points5. Monitoring ...", in every run so far); it now has one option per line. A rehearsal of the whole pilot grid (`smoke-finki-api6`, 36 runs) found three more problems, fixed the same night: a null in Gemma's offer ended a run (now an invalid offer, re-asked with the reason), Qwen wrote every plan in English in 2 of its 4 B1 runs (a plan outside the instruction language is now re-asked), and retries copied the rejected reply (a retry now asks afresh, without it). A check run of these fixes (`smoke-finki-api7`, 20 runs: A2, B1, B2) passed G1 and G2 for both models with 0 errors and no copied rejections; it showed Qwen alternating between two messages in stalemates, so the repeat check now compares with every earlier message. Details in [infra/local/README.md](infra/local/README.md).
- **Pilot** ([pilot.yaml](configs/experiments/pilot.yaml): A1, A2, B1, B2, B3, C1 x P1 and P2 x 10 repetitions x 2 negotiators = 360 runs; plus the A/A test, 40 runs). Gates, read off `python -m negmt.summary logs/pilot --aa logs/aa-test`, which prints them per negotiator:

  | Gate | Measure | Pass | If it fails |
  |---|---|---|---|
  | G1 Format | replies valid on the first try (a soft-check retry, §5, is not a format failure); runs ending in `error` | ≥ 95%; ≤ 2% | inspect the failing replies; if one model fails, use the other (§8) |
  | G2 Language | messages in the dialogue language; plans in the instruction language | ≥ 99%; ≥ 95% | same as G1 |
  | G3 Unawareness | messages or plans mentioning translation | report it; look closely if > 5% | it is a finding, not a bug |
  | G4 Calibration | A1 agreement rate, P1 and P2 pooled; each pairing alone | 40–80%; 15–95% | below: both BATNAs 45 → 40; above: 45 → 50; rerun A1 only (20 runs per model, about 1 hour); at most twice. *Per negotiator model (5 Dec):* after the pilot fixes the two models fell on opposite sides at 45 (Gemma 19/20, Qwen 6/20), so each model gets its own value (`batna_by_model` in `ostra.yaml`; both roles get the same value). Second calibration, with the value check: Qwen 11/20 at 45 (pass); Gemma 18/20 at 50 (fail) and 14/20 at 55 (pass). Chosen: Qwen 45, Gemma 55 |
  | G5 Rationality | missed deals among A1 no-deal endings | ≤ 25% | report it; if one model fails and the other passes, prefer the other |
  | G6 Comprehension | misread issue readings in A1 | ≤ 10% | the per-issue measure is too noisy: use the judge's offer extraction (§9) as the main comprehension measure |
  | G7 A/A | C1 with the identity translator vs A1 | the 95% interval of the difference in agreement rates contains 0 (Newcombe), and the identity channel changes no message. *Changed 5 Dec:* the first rule, rates within each other's 95% intervals, fails by chance in 20-27% of comparisons of identical conditions at 20 runs each (simulated); its verdict is still printed | find the difference before the main runs |
  | G8 MT2 | *v5:* Mistral Small 3.2 vs NLLB-600M on 200 pilot messages, both directions: CometKiwi, number-and-unit errors, and whether the 10 test sentences keep "recognizes / acknowledges / takes note" apart (`python -m negmt.mtcompare logs/pilot --systems mistral-small-mt nllb-200-600m --cometkiwi`). *v4:* Hy-MT2 vs TranslateGemma | *v5:* Mistral is the stronger system (higher CometKiwi, no more number errors), as the weaker/stronger contrast assumes. *v4:* Hy-MT2 stays unless TranslateGemma is ≥ 0.02 CometKiwi better | *v5:* no other LLM translator on the key: report it and describe B2 vs B3 as two kinds of MT, not weaker vs stronger. *v4:* switch MT2 (§8) |
  | G9 Speed | projected main-grid time from the pilot's real speed (the summary prints it from the log files' times, over active time: gaps of 30 minutes or more are left out, and from the key's token limit) | *v5:* ≤ 48 hours on the key (proposed). *v4:* ≤ 16 hours on the granted GPUs | cut per §15 |

- **Pilot results (5 Dec; full report: [docs/pilot-report.md](docs/pilot-report.md)):** 360 runs and the A/A test (40) with no crashed run and one error run. G1, G2, G3 (0 mentions of translation), G5 and G6 pass for both negotiators; G4 fails for Gemma (A1 19/20) and passes for Qwen (15/20); G7 passes under the corrected rule (identity channel: 0 of 472 messages changed); G9 about 25 hours (78 runs per hour of active time). What the pilot found and fixed: offers between or across the options caused every illusory agreement (none came from translation; 3 more in the A/A test), deals below a walk-away value (27 of 286) and missed deals (Qwen 20 of 59 no-deal endings), and Gemma's figure-less Russian openings inflating misreads with nulls; the prompts got the rules in §5. After the fixes, the walk-away values were recalibrated per negotiator model (`calib-a1-45`, `calib-a1-50`, then with the value check `calib-v2-g50-q45`, `calib-v2-g55-q40`): Qwen 45, Gemma 55. G8 passes: Mistral is the stronger translator (CometKiwi 0.829 vs 0.803; 1 vs 51 of 200 messages with a number or unit error). The check run of the fixes (`pilot-fixcheck`, 84 runs in A2 and the B cells) confirmed them: values off the option list fell from 10.6% to 0.1% of Qwen's messages, Gemma's blank readings from 13.6% to 0.4%, and 1 deal was below a walk-away value (22 in the same pilot cells). It also found three things:
  - a gap in the value check, now fixed: a last message that lets the talks run out is checked like a walk-away;
  - agents proposing terms they would not accept themselves. This is now measured as `own_offer_refused`; the protocol stays as calibrated (decided 5 Dec), and the paper reports agreement with and without these endings;
  - Qwen repeating itself twice as often under Russian instructions.

  G9 from the check run: about 28 hours for the main grid.

  Before the main runs (5 Dec evening):
  - A smoke run of the three cells the pilot never ran with the hosted models (A3, A4, C2; 24 runs) passed G1–G3 for both negotiators, with no crash.
  - It found that a walk-away whose reading has blanks gets past the value check (pilot report finding 16). This is measured as `missed_unread`, not fixed: re-asking over blank readings made Gemma invent options before.
  - The main grid runs under `python -m negmt.supervise`, which keeps it going through crashed runs, outages, a dead NLLB service, a hung runner, sleep and reboots ([infra/local/README.md](infra/local/README.md), "Running the main grid").
  - A rehearsal on the code to be frozen (`rehearsal-main`: all 12 cell variants, both negotiators, 24 runs, started with the launcher) went on through a killed runner, a killed NLLB service, a simulated power cut and a stop request. Every run was logged once, and G1–G3 passed (pilot report §5).

  Then **freeze the design and analysis plan in the repo** (git tag `v1.0-frozen`) before the main runs: done 5 Dec.

## 15. Timeline

| Dates | Work | Milestone |
|---|---|---|
| Wed 25 - Thu 26 Nov | Design, scenario, protocol, orchestrator, EN materials, model client, runner | Pipeline runs with fakes (done) |
| Fri 27 - Sat 28 Nov | RU drafts and review sheet; retrieval; MT adapters; laptop stack; 12 laptop smoke negotiations; fixes from them; compute model v2 | Software ready for any model (done) |
| Sun 29 - Mon 30 Nov | Done 29 Nov: Hugging Face access, Hy-MT2 and CometKiwi on the laptop, analysis, back-translation, G8 and judge code, job scripts, template checks. Still: send the FINKI follow-up (Mon morning); find the reviewer and send the sheet; paper skeleton | Follow-up sent; reviewer working |
| Tue 1 - Wed 2 Dec | If a slot: download 157 GB, container, FINKI smoke test (24 runs). Apply the reviewer's corrections (back Wed 2 Dec) | One real run per cell |
| **Wed 2 Dec, 18:00** | **Decision:** no FINKI slot by 10 Dec → fallback A, B or C (§11) | Compute settled |
| Thu 3 - Fri 4 Dec | Pilot (360 runs), A/A test (40), translator comparison; gates G1–G9 | Design frozen (`v1.0-frozen`); models confirmed |
| Sat 5 - Thu 10 Dec | Main runs (1,920; about 28 hours on FINKI's hosted key, gate G9), reruns; analysis code tested on the pilot logs | All runs done |
| Wed 9 - Mon 14 Dec | Back-translation, QE, judge (5–14 hours), the reviewer's 150 labels, kappa | Error analysis done |
| Fri 11 - Tue 15 Dec | Statistics, figures, examples | Results frozen |
| Tue 1 - Thu 17 Dec | Writing, in parallel | Full draft Thu 17 Dec |
| Fri 18 - Sun 20 Dec | Review, trim to 6 pages, template check | **Submit Sun 20 Dec** |

- The Russian prompts must be final before the main runs. If the review is late, the pilot uses the drafts and the main runs wait for the corrections.
- If we are behind on Thu 10 Dec, cut in this order:
  1. C2
  2. N from 40 to 30
  3. Gemma on the 8 key cells only
  4. P1

## 16. People and tasks

- **Russian reviewer** (find by **Mon 30 Nov**, about 10 h in total). What they review and where it is: [docs/russian-review/README.md](docs/russian-review/README.md) and [review-sheet.xlsx](docs/russian-review/review-sheet.xlsx).
  - Proofread the Russian materials by Wed 2 Dec (3-4 h).
  - Label 150 messages between 9 and 14 Dec (5-6 h, after a 30-minute calibration).
  - Check the paper's Russian examples by 17 Dec (30 min).
- **FINKI access:** first request answered 28 Nov (GPUs busy). Send the Part C follow-up on Mon 30 Nov. Then eduVPN and an SSH key.
- **Hugging Face:** an account and token, access to TranslateGemma (gated; request it now) and CometKiwi's licence.
- **Writing:** section owners still to be assigned.

## 17. Risks

| Risk | Mitigation |
|---|---|
| FINKI access late or denied | Follow-up with a 2-GPU minimum on Mon 30 Nov; decide by Wed 2 Dec; fallbacks in §11 |
| Weight downloads slow (157 GB) | Start the day access arrives; resumable script with pinned revisions; ask FINKI about the login node's link |
| Too little GPU memory for many parallel negotiations | FP8 weights (computed: 43 Qwen / 20 Gemma conversations per GPU); Gemma BF16 across 2 GPUs as fallback |
| Prefix caching does not work with Qwen's linear-attention layers | Up to +50% compute in the pessimistic line (§12); still under a day |
| The pinned vLLM version cannot load Qwen3.8 or Gemma 4 | Check in the first test job; pick the container version that lists both architectures |
| Open models weak in Russian | Pilot gates G1, G2, G6; reviewer spot checks; swap negotiators |
| Agents leave deals on the table (missed deals) | Gate G5; reported as an outcome, compared across conditions |
| Hy-MT2 weaker than claimed, or not loadable by the FINKI vLLM image | Translator comparison (G8); TranslateGemma as MT2 (client ready, `kind: translategemma`) |
| TranslateGemma access not approved in time | Request now; Gemma 4 31B back-translates instead |
| Judge unreliable | Reviewer's 150 labels plus a second judge; message-level categories instead of exact spans |
| Agreement rate at ceiling or floor | BATNA calibration (G4) |
| MT changes numbers or units | The number-and-unit check flags every case; such errors count as semantic errors (a finding) |
| The day-long main grid stops on the laptop (outage, crash, dead NLLB service, sleep, reboot) | `negmt.supervise`: passes until every run is logged, waits out outages, restarts the NLLB service and the runner, keeps Windows awake, restarts at logon; logs are fsynced and checked, cut-short ones redone |
| No Russian reviewer found | Second-judge agreement plus a stated limitation |
| 6-page limit | Plan the figures early; one extra page at EUR 50 as a last resort |

## 18. Verification status

**Verified:**
- MIPRO deadline and format.
- FINKI hardware (2 nodes x 4 A100 80 GB, SLURM, eduVPN, Apptainer) and the access process (open calls, reviewed every two months).
- From the model cards: Qwen3.8-27B (Apache 2.0, thinking switchable, vLLM support), Gemma 4 31B (Apache 2.0, 35+ languages out of the box), TranslateGemma 27B (Gemma terms, 55 languages), Hy-MT2-7B (Apache 2.0, Russian listed, vLLM documented), NLLB-200 (CC-BY-NC).
- **On Hugging Face (28 Nov):** every proposed checkpoint exists, with the sizes in §8; Qwen publishes an official FP8 build; Red Hat publishes FP8 builds of Gemma 4 31B; TranslateGemma is gated: Hugging Face lists access as reviewed by Google, though the card says requests are processed immediately; Tencent publishes Hy-MT2 GGUF builds.
- **From the models' configuration files (28 Nov):** Qwen3.8-27B keeps a full per-token cache in only 16 of its 64 layers (the rest are linear attention); Gemma 4 31B in 10 of 60 (the rest use a 1,024-token window). Hence the conversation counts in §8.
- **Measured (28 Nov):** prompt and reply sizes with the real tokenizers; the whole pipeline end to end with real (small) models on the laptop: llama.cpp with server-enforced JSON, NLLB-600M through the service, BGE-M3 retrieval across languages.
- WMT26 error-detection ranking (Gemma 4 31B F1 32.9 vs Gemini 3.6 Flash 34.1 vs GPT-5.6 Sol 32.0).
- vLLM structured outputs and prefix caching; FP8 weight-only on A100 through Marlin kernels.
- Llama 4 does not list Russian.
- Scenario properties (scripts and tests).
- The Russian drafts pass all automatic checks (27 Nov); the native-speaker review is still to come.

- **On the laptop (29 Nov):** Hy-MT2-7B (GGUF) runs with its card's prompt; CometKiwi runs offline. Hy-MT2 changed a number or unit in 1 of 5 English messages, NLLB-600M in 4 of 5, the 4B chat model in 2 of 5; none in Russian→English. CometKiwi barely separated them (0.81–0.85) and did not penalise the unit errors, so the number check and the judge stay necessary. Every system, Hy-MT2 included, rendered "acknowledges" (formula 1) as «признаёт» (formula 0), and «констатирует» came back as "notes" or "states".
- **Access (29 Nov):** the token reads TranslateGemma and CometKiwi.
- **Chat templates, checked 29 Nov with each checkpoint's real tokenizer files:** Qwen3.8-27B-FP8 takes a system message and, with `enable_thinking: false`, inserts an empty `<think></think>` block; Gemma 4 31B (Red Hat FP8) has its own system turn and an empty thought channel with thinking off (its default); TranslateGemma's template renders Google's instruction ("You are a professional English (en) to Russian (ru) translator ...") from the `en` / `ru` codes, and the client now drops the template's `<bos>` because vLLM adds its own; Hy-MT2-7B is `HunYuanDenseV1ForCausalLM` with no custom code.

- **Hosted models (4 Dec):** FINKI's LiteLLM serves `qwen3.8-flash-next`, `gemma4-26b-a4b` and `mistral-small-3.2-24b`; its model-info endpoint is closed to our key, so the checkpoints behind the names are not known. Thinking is switched off through `chat_template_kwargs` for Qwen and Gemma; JSON schemas are enforced for all three (Gemma loops under the grammar, so it uses JSON mode); prompts of ~15,000 tokens are accepted. A request sent on its own repeats its reply under the same seed, but under concurrent load the same request and seed gave six different replies for Qwen and for Gemma (5 Dec; on 4 Dec this was tested only on single requests), so seeds do not make a run reproducible. NLLB-600M with CTranslate2 int8: ~3 s per 100-word message on the laptop's CPU when idle; it needs the input cleaning its training data had (Moses punctuation, NFKC): without it, it dropped «quoted» Russian phrases (5 Dec).
- **Mistral Small 3.2 model card (4 Dec):** Mistral-Small-3.2-24B-Instruct-2506, 24B parameters, Apache 2.0; the card recommends temperature 0.15 and a system prompt for chat use; we translate at temperature 0 with a single user message.

**Not yet verified:**
- Which checkpoints, quantization, vLLM version and context length are behind FINKI's three model names (asked of FINKI); whether the key is shared with other users.
- Russian support of the hosted models: the Mistral Small 3.2 card does not list its languages; the smoke runs showed fluent Russian from all three.
- The Russian quality of Qwen3.8-27B, Gemma 4 and TranslateGemma (their cards don't name Russian), and whether FP8 changes it.
- Hy-MT2's quality claims (self-reported). Its prompt now follows the card; whether vLLM's released image loads it (the card says to build vLLM from source).
- How TranslateGemma's special prompt format works through vLLM's chat API. The client renders the prompt with the checkpoint's own chat template and sends it as a plain completion, so this no longer blocks anything.
- Which vLLM version loads both negotiator architectures and Hy-MT2; prefix caching for hybrid (linear-attention) models.
- FINKI job limits, internet access, download speed and quotas.
- The real throughput on A100s.

## 19. Open items

| # | Item | Who | When |
|---|---|---|---|
| 1 | Send the Part C follow-up to FINKI | you (with the supervisor) | Mon 30 Nov, morning |
| 2 | ~~Hugging Face token; TranslateGemma access; CometKiwi licence~~ | you | done 29 Nov |
| 3 | Find the Russian reviewer; send the guide and the sheet | you | Mon 30 Nov |
| 4 | Choose the fallback if FINKI has no slot (A, B or C, §11) | you | Wed 2 Dec, 18:00 |
| 5 | Author list; Overleaf or local LaTeX | you | Mon 30 Nov |
| 6 | Whether to cite any of our own earlier work (optional) | you | before writing |
| 7 | Confirm the model line-up from the pilot gates | both | after the pilot |
| 8 | Ask FINKI: checkpoints, quantization, vLLM version and context length behind the three names; whether the key is shared; a higher token limit for the main run | you | before the main run |
| 9 | Native check of the new Russian retry sentences (`repeated_message`, `plan_language`, `accept_below_walkaway`, `walkaway_from_better`, `timeout_from_better` in configs/prompts/errors.yaml) and the sentences added to the Russian instructions after the pilot (CHECKLIST.md): **approved by the team, 5 Dec** | reviewer | before the main runs |
| 10 | Back up `logs/` and `cache/` after every session (not in git) | you | ongoing |
| 11 | Approve G9's new limit (≤ 48 hours on the key) | both | before the pilot |

## 20. Paper outline (6 pages including references)

| Section | Pages |
|---|---|
| Introduction | 0.6 |
| Related work | 0.6 |
| Framework and scenario (architecture figure, issue table) | 1.0 |
| Design and metrics (conditions table) | 0.8 |
| Results (outcome table, agreement/utility figure, concession curves, error-category and pragmatic-drift figure, 2-3 translated examples) | 1.6 |
| Discussion and limitations | 0.5 |
| Conclusion | 0.2 |
| References (about 20-25) | 0.6 |

## Sources

- MIPRO 2027 call for papers: https://mipro.hr/CallForPapers/tabid/176/language/en-US/Default.aspx
- MIPRO author instructions: https://mipro.hr/Uputezaautore/AuthorsInstructionsENMIPRO/tabid/191/language/en-US/Default.aspx
- FINKI OSC lab GPU cluster: https://osc-lab.finki.ukim.mk/en/usage-of-gpgpu-cluster/ and access: https://osc-lab.finki.ukim.mk/en/access-to-the-resources/
- WMT26 quality-evaluation findings: https://www2.statmt.org/wmt26/pdf/2026.wmt-1.49.pdf
- WMT25 general MT findings: https://aclanthology.org/anthology-files/pdf/wmt.real/2025.wmt-1.1.pdf
- Model cards: https://huggingface.co/Qwen/Qwen3.8-27B (FP8: https://huggingface.co/Qwen/Qwen3.8-27B-FP8), https://huggingface.co/google/gemma-4-31B-it (FP8: https://huggingface.co/RedHatAI/gemma-4-31B-it-FP8-dynamic), https://huggingface.co/google/translategemma-27b-it, https://huggingface.co/tencent/Hy-MT2-7B, https://huggingface.co/facebook/nllb-200-3.3B, https://huggingface.co/meta-llama/Llama-4-Scout-17B-16E-Instruct
- vLLM FP8 on Ampere: https://github.com/vllm-project/vllm/pull/5975
- Related work: arXiv 2601.04387, 2611.00300, 2510.08098, 2609.15079; MandateBench (NeurIPS 2026); LLM-Deliberation (arXiv 2309.17234)
