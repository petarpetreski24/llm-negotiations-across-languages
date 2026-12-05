# Pilot report (5 Dec 2026)

The pilot ([configs/experiments/pilot.yaml](../configs/experiments/pilot.yaml)) ran cells A1, A2, B1, B2, B3 and C1 (with the swaps), both pairings and both negotiators (`qwen3.8-flash-next`, `gemma4-26b-a4b`; proposed, not confirmed), 10 repetitions: 360 runs. The A/A test ([aa-test.yaml](../configs/experiments/aa-test.yaml)) ran C1 with the identity translator: 40 runs. All numbers below come from `python -m negmt.summary logs/pilot --aa logs/aa-test`, `python -m negmt.analysis logs/pilot` and the checks named in each finding; the logs are not in git.

**In short.** The pipeline worked: 360 of 360 runs logged, no crashed run, one run (0.3%) ended in an error, format and language were nearly perfect, and no agent mentioned translation. The pilot, and the calibration runs after its fixes, found five problems in the design, all fixed before the main runs:
1. Gemma agrees almost always (97%).
2. Illusory agreements came from offers between or across the options, not from translation.
3. About one deal in ten was below a side's walk-away value.
4. Gemma under Russian instructions often opened without figures, which inflates "misreads".
5. The agents often misjudge what an offer is worth to them, so some acceptances and walk-aways contradict their own score tables (finding 11, found in the calibration).

Two gate failures (G7, G9) were artefacts of how the gates were computed. Both are fixed, and the original verdicts are kept in the output. G8 passes: Mistral is the stronger translator, as the design assumes.

The check run of the fixes (84 runs, §5) confirmed them:
- values off the option list fell from 10.6% to 0.1% of Qwen's messages;
- Gemma's blank readings fell from 13.6% to 0.4%;
- 1 deal was below a walk-away value, against 22 in the same pilot cells;
- Qwen's missed deals fell from 16 of 45 no-deal endings to 2 of 16.

It found three more things:
- a gap in the value check, now fixed (finding 14);
- agents proposing terms they would not accept themselves, which makes 6 of Gemma's 10 no-deal endings (finding 13). It is measured, and the team kept the protocol as calibrated (5 Dec);
- Qwen repeating itself twice as often under Russian instructions (finding 15).

Kept as findings, not fixed, because they are what the study measures:
- NLLB's unit errors on Qwen's abbreviation "bcm" (finding 5);
- the joint-statement trap (finding 6);
- the Russian-instructed side scoring less (finding 7, preliminary; the gap shrank after the fixes);
- the translators mangling the fictional country names (finding 12).

Infrastructure (§1):
- a session ending stopped the pilot once;
- leftover watcher processes piled up (fixed);
- stopping a background shell did not stop the runner.

§6 says how to run the main grid so these cannot recur.

Before the main runs (5 Dec evening):
- A smoke run of the three cells the pilot never ran with the hosted models (A3, A4, C2; 24 runs, §5) passed G1–G3 for both negotiators with no crash. It found that a walk-away whose reading has blanks gets past the value check (finding 16: the only 2 walk-aways from a better offer in 108 runs; measured, not fixed).
- An audit of what could stop a day-long run found seven gaps (§1). A supervisor now handles them, and a drill in which the NLLB service and then the runner were killed mid-run confirmed that it recovers on its own (§5).
- A rehearsal of the main grid on the code to be frozen (all 12 cell variants, both negotiators, 24 runs, started with the launcher) went on through four interruptions made on purpose: the runner, the NLLB service and the whole supervisor were killed mid-run, and a stop was requested. Every run was logged once and whole, and G1–G3 passed (§5).

## 1. What ran, and the infrastructure

| | Pilot | A/A test |
|---|---|---|
| Runs logged / crashed / ended in error | 360 / 0 / 1 | 40 / 0 / 0 |
| Outcomes | 286 deals, 48 walk-aways, 13 timeouts, 12 illusory, 1 error | 31 deals, 4 walk-aways, 2 timeouts, 3 illusory |
| Replies; valid at the first try | 4,735; 99.6% | 512; 99.4% |
| Retries (reasons) | 317 (repeated message 270, plan language 30, invalid offer 11, not JSON 3, unknown issue 2, schema 1) | 28 |
| Tokens per run | 62k (Gemma 43k, Qwen 82k) | 54k |

- **The session that supervised the pilot ended at about 04:07, at 62 of 360 runs.** The NLLB service and the driver were started from that session, so they stopped with it. They were restarted at 09:55. The runner skipped the 62 logged runs, and logs are written only when a run ends, so there were no partial or duplicate files. For the main runs (about 25 hours), start the NLLB service and the driver outside any assistant session, so a session ending cannot stop them (§6).
- **Speed:** 78 runs per hour of active time, so the main grid (1,920 runs) needs about 25 hours. The key's token limit sets a floor of 20 hours.
- **Memory:** the runner held about 5.5 GB and the NLLB service about 3.2 GB, both stable. An earlier squeeze came from other programs, not from the pipeline.
- **Leftover watchers (fixed):**
  - The problem: each assistant monitor runs `watch_console.sh` for at most 30 minutes. When a monitor timed out, the script and its `tail`/`awk` kept running. 12 of them, each holding the console logs open, had piled up from the pilot and the calibration. Over the 25-hour main runs, there would have been about 50.
  - The fix: the script now ends when the process that started it is gone (`tail --pid`) or when every experiment it watches has ended. Both cases were tested.
  - The leftovers were stopped.
  - Confirmed during the check run: a watch that expired left no process behind.
- **Stopping a run from an assistant session does not stop the runner on Windows:**
  - Stopping the calibration's background shell left `run_experiments.sh` and its Python runner running, and the step went on.
  - This is harmless (the step was let to finish), but to stop a run, stop the runner process itself, or press Ctrl+C in the window that started it.
- **Audit for the main runs (5 Dec evening):** what could stop a day-long run on the laptop, and what now handles it. The supervisor (`python -m negmt.supervise`, started by `infra/local/start_run.ps1`) is described in [infra/local/README.md](../infra/local/README.md), "Running the main grid".
  - `run_experiments.sh` gave up after three passes, so a long outage left runs undone. The supervisor runs passes until every run is logged.
  - During an outage, every remaining run of a pass failed in turn. The runner now stops a pass after 16 crashes in a row, and the supervisor waits until the models answer.
  - Nothing restarted a dead NLLB service, a dead runner or a hung one. The supervisor does.
  - Windows could go to sleep. It is kept awake while the supervisor runs.
  - A power cut could leave a log cut short that counted as done, or a damaged cache entry that crashed every rerun of its run. Logs are now on disk (fsync) before they count and are checked before each pass, so cut-short ones are redone; a damaged cache entry counts as a miss.
  - A run's header did not show uncommitted code. `meta.git` now ends in `-dirty` when code, configs or prompts differ from the commit.
  - A process started from an assistant session belongs to that session's job, and the app can end it (checked: Windows job objects). The launcher is run from your own PowerShell window, and `-ResumeAtLogon` starts the supervisor again after a reboot.

## 2. Gates (PLAN.md §14)

| Gate | Gemma | Qwen | Verdict |
|---|---|---|---|
| G1 format | 99.3% valid at the first try, 0.6% error runs | 99.9%, 0% | pass |
| G2 language | messages 100%, plans 100% | 100%, 100% | pass |
| G3 unawareness | 0 of 1,905 replies mention translation | 0 of 2,830 | report: 0 |
| G4 calibration | A1 19/20 = 95% | A1 15/20 = 75% | **Gemma fails** (above 80%): finding 1. After the fixes, at 45: Gemma 19/20, Qwen 6/20, so the values are set per model. Second calibration, with the value check: Gemma 14/20 at 55, Qwen 11/20 at 45, both pass (§5) |
| G5 rationality | 0/1 missed deals in A1 | 1/5 | pass |
| G6 comprehension | A1 misread 0.8% | 3.2% | pass |
| G7 A/A | 20/20 vs A1 19/20 | 11/20 vs 15/20 | first rule: **fail** per model, pass pooled; corrected rule: pass (finding 9) |
| G8 MT2 | Mistral vs NLLB on 200 pilot messages: CometKiwi 0.829 vs 0.803, messages with a number or unit error 1 vs 51, formula checks 7/10 vs 6/10 | | pass: MT2 is the stronger system (§5) |
| G9 speed | about 25 h for the main grid | | pass. It first printed **fail** (56 h), because the 6-hour stop was counted (finding 10) |

## 3. Findings

Each finding gives the evidence, whether it was expected, and what was done about it.

### 1. Gemma agrees almost always (gate G4)
- **Evidence:** 174 of 180 Gemma runs ended in a deal, with 90–100% in every cell; A1 had 19 of 20. Qwen had 62% overall and 75% in A1.
- **Consequence:** with Gemma, agreement-rate contrasts between conditions cannot show anything.
- **Expected?** Partly: the smoke runs already had high deal rates.
- **Fix:** the pre-specified G4 steps (walk-away values 45 → 50 → 55, A1 reruns) plus the new acceptance rule (finding 3) and the value check (finding 11). After the fixes the two negotiators fell on opposite sides of the G4 range, so each has its own walk-away value. Gemma agrees in 14 of 20 A1 runs at 55, and Qwen in 11 of 20 at 45 (§5).

### 2. Illusory agreements came from the options, not from translation
None of the 12 illusory agreements in the pilot was caused by translation. Each was read in full:

| Cause | Runs |
|---|---|
| A value between two options: USD 150 million, 6 years, 25% and 15% of the electricity | 5 (all Qwen; 4 of them in A2 and B1, which have no translator) |
| A mix of two options or a wording of the agents' own: "joint technical commission with real-time data sharing", "long-standing dependence on the river", "no fund but an irrigation modernization grant", "equitable utilization with a note on historical use" | 5 |
| The sender's JSON offer differed from its own message: its message and plan said commission while the JSON said portal; its message said 30% while the JSON said 20% | 2 (Gemma) |

- **Without any translator:** 6 of the 12 came from cells with no translator (A2, B1), and the A/A test, whose translator changes nothing, had 3 more. Those 3 were 25% electricity; a fund the sender never mentioned, coded "USD 1 billion" by the sender and "no fund" by the reader; and a JSON offer of USD 100 million against a message saying USD 250 million.
- **How often agents offered off the list:** Qwen named a value that is not an option in 9.1% of its messages (258 of 2,830): electricity 178, release 70, compensation 36, filling 13. Gemma did so in 0.4% (8 of 1,905).
- **Consequence:** as the pilot ran, the illusory-agreement rate measured how two agents code a deal that is not on the list. It did not measure translation failure.
- **Expected?** Partly: the rehearsal (`smoke-finki-api6/7`) showed 2 such cases. The decision was left until the pilot.
- **Fix:** a new rule in both prompts: each issue is settled on one of its five options; the other delegation has the same options; propose and accept only these, never a value in between, a mix of two options or an option of your own. In addition, `my_offer` is now described as "the same one your message states". The analysis also counts apart the illusory agreements in which a side "accepted" terms that are neither its own reading of the other side's offer nor its own previous offer (`illusory_changed_terms`): a new proposal sent as an acceptance, which the check run produced once (§5). None of the pilot's 12 or the A/A test's 3 is of that kind.

### 3. Deals below a walk-away value, and missed deals
- **Below walk-away:** 27 of 286 deals left one side below its walk-away value. All 27 were accepted by Doves (23 by Veskaria; Qwen's Veskaria in 16 of its 112 deals). The accepting side's plans show why:
  - 9 added up wrongly, leaving issues out or misreading their own table, and believed the total was above 45;
  - about 15 estimated the total ("~46 points") without adding it up;
  - 3 added up correctly and accepted anyway "for stability".
- **Missed deals:** in 20 of Qwen's 59 no-deal endings, the side that ended the talks had an offer on the table worth more to it than walking away. Nearly all of Qwen's walk-aways came at the very last message (turns 19–20), mostly from Veskaria (37 of 46).
- **Expected?** The smoke runs showed single cases; the scale is new.
- **Fix:** the prompt now says "Before you accept or walk away, add up what the terms on the table are worth to you in this table: accept only terms worth more than {walk-away} points". The old wording was "Accept only deals you judge better for your country than walking away". The calibration showed that the rule alone was not enough, because the agents add up wrongly; the value check of finding 11 completes it.

### 4. Most "misreads" are blank readings, and they follow the sender's language
- **Evidence:** 86.5% of misread readings are nulls ("not made clear", which the prompt allows). Only 1.1% of all readings name a wrong option, against 7.3% that are null.
- **Where the nulls come from:** Gemma under Russian instructions often opened without figures, in about half of its first messages in A2 against a fifth in A1. The other side then correctly answered null.
- **The nulls follow the sender's language:** with Gemma, 21% of readings of a Russian-instructed sender's message were null, whichever language the reader had (20.5% with an English reader, 21.5% with a Russian one). For an English-instructed sender it was 1–4%. Qwen shows no such pattern (4–6% everywhere). Wrong options stay at 1–2% in every combination.
- **Consequence:** Gemma's A2 "misread rate" is 26% and 19% (A1: 0% and 1.5%), but its wrong-option rate is 0.6% and 1.9%.
- **Misleading if read as:** "agents misunderstand Russian".
- **Expected?** Yes for nulls (smoke runs, README); no for the language pattern.
- **Fix:**
  - the prompt rule now reads "In every message, starting with your first, state your complete current proposal ... with the figure or the wording of your option on each of the six issues";
  - the summary and the analysis report the wrong-option rate (`wrong`) and the null rate next to the misread rate, and the translation-attributable misreading is given for both.

### 5. Translation errors: real, frequent with NLLB, driven by Qwen's "bcm"
- **Scale:** 314 of 2,455 translated messages had a number or unit change. Of these, 289 had a real error (sorted by kind: unit lost 349, unit changed 68, number added 13, number lost 8). The other 25 only had a unit added to a bare number ("фонд 250 млн" → "a $250 million fund"), which is usually right.
- **By system:** NLLB changed a number or unit in 36% (EN→RU) and 24% (RU→EN) of Qwen's messages, and 3–5% of Gemma's. Mistral did so in about 1%.
- **The cause is Qwen's abbreviation:** Qwen writes "bcm" on its own (the materials spell the unit out). NLLB renders it as "billion centimetres", "millimetres", "35 B.C." or "$30 billion". Full words come through intact (checked on the service).
- **Not fixed, by design:** this is a real weakness of the dedicated MT model on standard jargon, a model × translator interaction to report.
- **Readers mostly recover:** readings after a flagged translation were not misread more often (7.3% against 9.4% after unflagged ones).
- **Fix to the measure:** `textcheck.classify_changes` sorts the changes by kind, and the summary counts errors without the unit-added-only cases.

### 6. The joint-statement trap works, but only there
- **Overall:** translation raised null readings (misread with nulls, pooled: B2 +2.8, B3 +3.3, C1 +2.0 points). Wrong-option readings barely moved (B2 −0.1, B3 +0.3, C1 +0.1).
- **The exception:** Gemma's B2 (NLLB) readings of the joint statement, with wrong options up 3.0 points [0.4, 5.8]: the graded formulas merging in translation, as designed.
- **Expected?** Yes.

### 7. The side negotiating in Russian ends with fewer points
- **Evidence:** in every B cell the side with Russian instructions scored less than the side with English instructions:

  | Cell | Difference (points) | 95% interval |
  |---|---|---|
  | B1 | −1.5 | [−4.6, 1.6] |
  | B2 | −3.5 | [−7.0, 0.1] |
  | B3 | −4.3 | [−8.4, −0.3] |

  The swaps balance the roles.
- **Expected?** No. It is preliminary and may be linked to finding 4 (vaguer Russian proposals). Watch it in the check run and the main runs.

### 8. Other patterns, none of them a problem
- **Roles:** the upstream side (Aldoria) usually scores more (Qwen: 66 against 53 in P1). That follows from the story, and the swaps cancel it in the B cells.
- **Personas:** the Hawk shows: Aldoria scores 4–9 points more in P2 than in P1.
- **First mover:** no real effect; it is balanced by design.
- **Repetition:** Qwen repeated itself in 9.5% of replies, which were re-asked; 22 repeats were left after the retries.
- **Message length:** within the limit. The means were 78–114 words; 16 of 4,735 messages went over 150 words, the longest at 171.
- **Private points:** they stay private. Only 3 messages (Qwen) revealed a point total.
- **Retrieval:** in all 2,974 turns that got briefing excerpts, the excerpts were in the agent's instruction language, and no agent was shown the same section twice in a run. The opening message never gets excerpts (360 of 360), because there is no incoming message or plan to search with yet. Of the other turns, 32% added no new section, because the three best matches had already been shown: this is by design, since sections shown earlier stay in the conversation. This is the same in every condition; the paper now says "at every turn after the opening message".
- **Register:** no agent and no Mistral translation used the informal «ты/твой». NLLB did in 9 of its 497 translations into Russian ("Твой спрос на 40 миллиардов метров"), a small pragmatic error that the error analysis should count.

### 9. G7 (A/A) failed under its first rule, which was miscalibrated
- **The failure:** Qwen's identity C1 had 11/20 deals against A1's 15/20. 75% lies just outside [34%, 74%], so the rule "each rate inside the other's 95% interval" failed. Gemma failed it at 20/20 against 19/20.
- **No mechanical difference:** the identity channel changed 0 of 472 messages, and the system prompts and agent settings were byte-identical to A1's. Fisher's test gives p = 0.32 (Qwen) and 1.0 (Gemma).
- **The rule fails by chance:** simulated, it fails in 20–27% of comparisons between two identical conditions at 20 runs each, and in 42% near a 90% rate.
- **Fix:** G7 now passes when the 95% interval of the difference (Newcombe) contains 0 (about 5% false failures) and the identity channel changed nothing. The first rule's verdict is still printed.
- **Misleading if read as an MT effect:** Qwen's real NLLB round trip (C1) also had 55% deals against 75% in A1. The A/A run shows that a gap this size happens by chance at this sample size.
- **Other measures in the A/A runs:**
  - rounds to a deal and joint utility do not differ (Mann-Whitney p ≥ 0.09);
  - Qwen's readers left more issues blank (5.8% against 2.6%, p = 0.02 by run-level bootstrap, one of six comparisons), with the same wrong-option rate (0.7% against 0.6%). The blanks follow messages that restated only some issues ("we accept your five-year fill if you raise the release to 40"). That is the sender's incomplete proposal, not the channel, and the new rule in finding 4 targets it.

### 10. Bugs found in the analysis code
- **G9 speed:** the speed came from the first and last log times, so the 6-hour stop counted as run time (34 runs/h, 56 h, fail). Gaps of 30 minutes or more are now left out (78 runs/h, about 25 h).
- **Wilson interval:** for k = n, rounding put the upper bound at 0.9999999999999999, below the rate itself. That produced negative error bars, which crashed the figures, and could fail G7 on its own. The bounds now always contain the rate.
- **The one error run:** Gemma (JSON mode) wrote a reading of 1.5 for a 15% electricity offer. It was re-asked three times as "wrong type" and the run ended. Such a value is now named as an option that does not exist (`invalid_option`), which says what is wrong.
- **G8's error count** counted a unit added to a bare number as an error, unlike the summary. Both now use the same definition (`textcheck.classify_changes`).

### 11. The agents misjudge what an offer is worth to them (found in the calibration)
- **Evidence:** Qwen's plans name a total for the other side's proposal ("Veskaria's offer scores 31 points") in 657 pilot replies. In 77% of them the total is more than 2 points away from the true value of Qwen's own reading, and in 34% it lies on the wrong side of the walk-away value, nearly always too low. Some are slips of addition ("19+5+25+1+10+4 = 31", which is 64); most are guesses ("~26 points"). Gemma writes its sums out and is usually right. (Pattern-matched; Gemma's longer sums are harder to match, so its share is not given.)
- **Where it decides an outcome** (exact, from the replies): in the pilot, 36 acceptances were of terms worth no more than the walk-away value by the accepting side's own table (Gemma 13 of 359, Qwen 23 of 257). And 12 of Qwen's 46 walk-aways left a proposal that, as Qwen had read it, was worth more than walking away.
- **The add-up rule of finding 3 did not fix it:** in the A1 calibration with the new prompts (`calib-a1-45`), Gemma still accepted deals worth 41 and 42. Qwen walked away from proposals worth 48, 49, 59 and 61 to it, and its agreement rate fell from 75% to 30%. Qwen now holds out against offers it undervalues, and the other side, which now adds up, walks away rather than accept less than its walk-away value.
- **Consequence:** without a fix, agreement rates would measure arithmetic as much as negotiation and comprehension, and Qwen's would sit below the G4 range.
- **Expected?** No. The smoke runs showed single cases.
- **Fix: a value check on the two decisions that end the talks** (commit `a6b2ce9`). An agent may accept terms worth no more than its walk-away value, or walk away from a proposal that, as it read it (all six issues read), is worth more. The code then works out the value from the agent's own table and asks again, at most twice like the other soft checks, for example: "by your score table, the terms in accepted_terms add up to 41 points, no more than the 45 points you get by walking away; add up the points again and decide again".
  - The value comes from the agent's own accepted terms or reading, never from what the other side actually offered, so a misreading caused by translation still counts as the agent's reading.
  - An agent that keeps its decision is taken at its word, and the decision is logged.
  - The turns in between ("continue") are not checked: holding out on a misjudged offer stays part of the negotiation.
  - Extended after the check run: a "continue" in the last message of the talks ends them like a walk-away, so it is checked the same way (`timeout_from_better`, §5).
  - On the logged runs the check would have re-asked 48 of the pilot's 664 acceptances and walk-aways, and 6 of the calibration's 67.

### 12. The translators mangle the fictional country names (found in the G8 check)
- **Evidence:** names come through as the materials write them in only 46–67% of the pilot's translations. The rest are a variant spelling, another form, or no name at all. One row per name in the source:

  | Translation | Kept | Variant spelling | Another form | Not found |
  |---|---|---|---|---|
  | Mistral EN→RU (574 names) | 62% | 31% («Алдория») | 1% | 6% |
  | Mistral RU→EN (464) | 48% | 36% ("Vescaria") | 16% ("Veska", "Veskar") | 0% |
  | NLLB EN→RU (565) | 67% | 0% | 18% («Ольдории», «Олдории») | 15% |
  | NLLB RU→EN (515) | 57% | 19% ("Veskariya") | 22% ("Aldour", "Aldoury", "Vespasian") | 2% |
  | NLLB round trip (606) | 46% | 23% | 28% ("Oldoria", "Vescalia", "Vespasian") | 3% |

- **Harmless to the readings:** after a translation that mangled a name, the receiver's reading of the offer named a wrong option as often as after one that kept the names (1.2–1.7% for both systems), with fewer nulls.
- **Consequence:** a real named-entity error, which the error judge counts (`named_entity`). Part of it comes from the names being fictional: the translators know real country names. The paper should say so as a limitation.
- **Expected?** No: the names were not checked before.
- **Fix:** none to the design, since the materials are confirmed and the error is how the systems behave. The judge's error types already cover it.

### 13. Agents propose terms they would not accept themselves (found in the check run)
- **Evidence:** a side proposes terms worth no more than its own walk-away value, the other side accepts them, and the proposer then adds them up and walks away: «8 (filling) + 15 (release) + 2 (compensation) + 12 (electricity) + 10 (monitoring) + 7 (communique) = 54 балла. Стоп, по моим расчетам 54 < 55». Gemma's plans add up the other side's offers, but rarely their own counter-offers, or add them up wrongly ("I must offer one last package that stays above 55", followed by an offer worth 51).
- **How often** (cells A2, B1, B2, B3 unless stated):

  | | Proposals worth no more than the proposer's walk-away value (English / Russian instructions) | No-deal endings in which a side refused its own proposal just accepted by the other side |
  |---|---|---|
  | Gemma, pilot (45) | 1.6% / 2.4% | 1 of 1 |
  | Gemma, A1 calibration at 55 | 12% (English only) | 1 of 6 |
  | Gemma, check run (55) | 8.3% / 10.8% | 6 of 10 |
  | Qwen, pilot (45) | 2.0% / 4.3% | 3 of 45 |
  | Qwen, check run (45) | 0.4% / 3.7% | 1 of 16 |

- **Why Gemma at 55:** only 4.9% of the possible deals are worth more than 55 to both sides, so a concession easily crosses the proposer's own line.
- **The value check leaves it alone, rightly:** walking away from terms worth less than walking away is correct by the agent's own table. The mistake is the proposal, and proposals ("continue") are not checked.
- **Consequence:** 6 of Gemma's 42 check runs ended this way, so part of Gemma's no-deal rate measures adding up at the proposal step. All 6 refusers were Doves, 4 of them under Russian instructions. Within a model this is noise if it is equal across conditions, and part of a language effect if it is not: Qwen proposes below its own walk-away value ten times as often under Russian instructions as under English ones.
- **Expected?** No.
- **Fix: measured, not prevented.** The analysis flags these endings (`own_offer_refused`), so the paper can report agreement with and without them and check whether they differ by condition. A value check on proposals would remove them, but:
  - it would change the negotiations after the calibration, and Gemma's agreement could rise above the G4 range, whose rule allows Gemma no third step;
  - it would remove adding-up errors that may be part of the language effect the study measures.

  **Decided (5 Dec):** no value check on proposals. The paper reports agreement with and without these endings (§6).

### 14. The value check missed a last message that let the talks run out (found in the check run; fixed)
- **Evidence:** in the last message of a check run (Qwen, B3), Aldoria read an offer worth 75 to it, wrote "25+10+25+1+10+4" as 41 in its plan, and answered "continue". The talks ended without a deal. A "continue" in the last message of the talks ends them just like a walk-away, but the value check looked only at walk-aways.
- **How often:** 8 Qwen runs in all the logs: 5 of the pilot's 13 timeouts (before the value check), 1 in each of the first two calibrations, 1 of the check run's 3 timeouts. None in the two calibrations that set the walk-away values.
- **Expected?** No: a gap in the check's design.
- **Fix:** a "continue" after which the talks end is now checked like a walk-away (`timeout_from_better`). That is the last message of the talks, or the reply to an acceptance made in the other side's last message. The retry says "this is the last message of the talks, and unless you accept, they end without an agreement".
  - The orchestrator tells the agent which reply is final, since the first mover's tenth message is not.
  - Tests cover both cases.
  - The case never arose in `calib-v2-g50-q45` or `calib-v2-g55-q40`, so the calibration stands.
  - The new Russian sentence is on the reviewer's list (CHECKLIST.md).

### 15. Qwen repeats itself twice as often under Russian instructions (found in the check run)
- **Evidence:** Qwen was asked again for a repeated message in 15.2% of its replies under Russian instructions and 7.3% under English ones (pilot, same cells: 9.1% and 4.8%). 16 of the 17 repeats left after two re-asks were in Russian. Gemma never repeated itself.
- **Why both rates rose (an assumption, not tested):** every message now restates the complete proposal, so a side that holds its position writes messages that are more alike.
- **The re-ask does not push concessions much:** the offer stayed the same in 82% of the re-asked turns (pilot: 72%). When it changed, its value to the speaker moved by −1.0 points on average (pilot: −3.9).
- **Consequence:** this is a language effect in the negotiator, not in the translation. It also costs tokens: Qwen's runs use 96k tokens against Gemma's 51k. The analysis counts the re-asks per run (`repeats`), so the paper can compare conditions.
- **Expected?** Partly: finding 8 noted Qwen's repetition; the language difference is new.
- **Fix:** none; the re-ask already says the offer may stay the same.

### 16. A walk-away whose reading has blanks gets past the value check (found in the smoke run of A3, A4 and C2)
- **Evidence:** in `smoke-finki-api8` (§5), Qwen walked away from an offer worth more to it than walking away (A3: English instructions, Russian dialogue). The other side's last messages restated only the release («40 млрд м³») and "all the other terms". So the walking side left four of six issues blank in its reading, and its plan put the offer at "~35".
- **Why the check let it through:** the value check adds up a reading only when every issue is filled in, so it did not ask again.
- **How often:** in the check run and this smoke run together (108 runs), the only two walk-aways from a better offer both had blank readings. With complete readings there were none.
- **Why not fixed:**
  - Asking again over blank readings was tried before (`smoke-finki-api5`) and made Gemma invent options nobody had proposed. That is why blank readings are only logged (`nothing_understood`).
  - Filling the blanks from the other side's true offer would hand the agent what the translation may have lost.
  - The value check stays as calibrated.
- **Measured:** the analysis flags these runs (`missed_unread`, also per cell in the outcomes table), so the paper can report missed deals with and without them. Blank readings follow the sender's language (finding 4), so this may weigh more on the Russian cells; the flag lets the paper check.
- **Expected?** Partly: blank readings were finding 4. That they open a way past the value check is new.

## 4. What could mislead in the pilot's numbers
- Gemma's high misread rates in A2 and the B cells: mostly nulls after vague Russian openings (finding 4).
- Illusory agreements as a translation measure: half came from cells without a translator, plus 3 in the A/A test (finding 2).
- Qwen's C1 drop: the identity A/A drop is just as large (finding 9).
- Translation error counts: they include a few correct unit additions, and they depend on how the negotiator writes units (finding 5).
- Qwen's walk-aways: nearly all at the last message, so they are close to timeouts; 20 of 59 were missed deals.
- Agreement rates as a measure of bargaining: before the value check, some deals and walk-aways came from wrong sums (finding 11).
- G7 and G9 failures: artefacts (findings 9, 10).
- Gemma's no-deal endings at 55: most are a side refusing its own accepted proposal, an adding-up error rather than a failure to agree (finding 13).
- Translation error counts as harm: NLLB's unit errors did not change how the receivers read the release issue (finding 5, §5).
- Gemma's agreement rates across runs: the pilot ran at 45, the calibration steps at 45, 50 and 55, and the check run at 55, so only runs at the same value compare.

## 5. Fixes tested

Committed in `cd33f4b` (prompt rules, retry, Wilson), `240561f` (analysis and gates), `a6b2ce9` (value check; walk-away values per negotiator model), `863ee1a` and `77d3613` (each logged run valued with its own walk-away values; the G4 line names them), `5f8b305` (the chosen walk-away values; the watcher fix), and after the check run the value check on the last message (finding 14) with the new measures (`illusory_changed_terms`, `own_offer_refused`, `repeats`). Tests: `pytest`, 346 passed; materials check (`python -m negmt.review check`): 0 errors.

### A1 calibration with the post-pilot prompts (before the value check)

| A1 deals (20 runs per model, no crashed run) | Gemma | Qwen |
|---|---|---|
| Pilot, old prompts, walk-away 45 | 19/20 | 15/20 |
| `calib-a1-45`: new prompts, 45 | 19/20 (P1 10/10, P2 9/10) | 6/20 (P1 4/10, P2 2/10) |
| `calib-a1-50`: new prompts, 50 | 19/20 (P1 10/10, P2 9/10) | 6/20 (P1 5/10, P2 1/10) |

- **The options-only rule works:** Qwen named a value off the option list in 0.9% and 0.6% of its A1 messages (pilot A1: 7.2%; Gemma 0% throughout). No A1 run ended in an illusory agreement.
- **The walk-away value barely moves the agreement rate:** at 50 as at 45, Gemma agreed in 19 of 20 runs and Qwen in 6 of 20. Gemma bargains to just above the value, whatever it is: the weaker side's points in its deals were 41–53 at 45 and 50–56 at 50, and no deal was below 50.
- **Qwen's fall from 15/20 to 6/20** comes from finding 11: under the add-up rule, the side being offered too little now walks away, while Qwen's other side, misjudging the offers it gets, holds out. At 45, 5 of Qwen's 14 no-deal endings left a better offer on the table than walking away (G5 fails).
- **Consequence:** the value check (finding 11), and walk-away values per negotiator model, since one value cannot bring both models into the G4 range.

### Second calibration, with the value check
Both steps ran the rules after the pilot plus the value check, each model at its own walk-away value. The runs used copies of `configs/` (`NEGMT_CONFIG_ROOT`), and every log header records its values.

| A1 deals (20 runs per model, no crashed run, no error run) | Gemma | Qwen |
|---|---|---|
| `calib-v2-g50-q45`: Gemma 50, Qwen 45 | 18/20 (P1 9/10, P2 9/10): fail, above 80% | 11/20 (P1 7/10, P2 4/10): pass |
| `calib-v2-g55-q40`: Gemma 55, Qwen 40 | 14/20 (P1 8/10, P2 6/10): pass | 16/20 (P1 9/10, P2 7/10): pass, at the upper limit |

- **Chosen: Qwen 45, Gemma 55** (`batna_by_model` in `configs/scenario/ostra.yaml`).
  - Gemma: 55 was the second and last step the G4 rule allows.
  - Qwen passes at both 40 and 45. 45 sits in the middle of the range (55%) and is the design's value; 40 sits on its upper limit (80%).
  - The share of deals worth more than walking away to both sides is 29.2% at 45 and 4.9% at 55, and the most balanced deal gives both sides 69. So Gemma bargains in a much narrower space than Qwen. The analysis compares conditions within each model, so this does not confound a comparison, but the paper must say it.

- **The value check works as intended.** At 50/45 it re-asked 3 of the 76 acceptances and walk-aways, and each agent changed its decision:
  - Gemma's Aldoria had accepted terms worth 46 to it, and Gemma's Veskaria terms worth 43. Both made a counter-offer instead. One run ended in a deal; the other in a walk-away from an offer worth 46 to Aldoria (below 50).
  - Qwen's Veskaria had walked away from a proposal worth 49 to it. It accepted it instead, and the run ended in a deal.

  No deal was below a walk-away value (pilot: 27 of 286).
- **Qwen's agreement rate recovered at the same value of 45**, from 6/20 to 11/20. Without the check (`calib-a1-45`), Qwen walked away from or ran out of messages on offers worth 48, 49, 58, 59 and 61 to it. With it, the side ending the talks had offers worth 10–43 on the table, with one exception.
- **The exception, Qwen's one missed deal (G5: 1 of 9).** Aldoria offered "no cash fund, but USD 100 million in humanitarian aid through international agencies", an option of its own despite the options-only rule. Veskaria left the compensation issue blank in its reading and walked away from terms worth 56 to it. The check needs all six issues read, so it did not fire.
  - Filling the blank with the worst option would have caught this case. But it would also re-ask walk-aways caused by not understanding a translated offer, which the study measures, so the check stays as it is.
  - Invented options of this kind are rare: one Qwen run in 20 in each A1 set, before and after the fixes, and none with Gemma.
- **Gemma bargains to just above the value at every step:** the weaker side got 41–53 points in its deals at 45, 52–60 at 50 and 56–63 at 55. Its two walk-aways at 50 left offers worth 46 and 36 to the side that ended the talks.
- **Gemma at 55 is the first setting where it often fails to agree** (6 walk-aways), and all six were rational: the offers on the table were worth 29–54 to the side that ended the talks (G5: 0 of 6).
  - The value check re-asked 6 of Gemma's acceptances, of terms worth 51, 53, 54 and three times exactly 55. Every one became a counter-offer.
  - Exactly 55 is re-asked because the rule is "accept only terms worth more than" the walk-away value; a deal worth exactly that changes nothing for the side.
  - Its runs took more messages, 56k tokens per run against 41k at 50.
- **Qwen at 40:** its four walk-aways left offers worth 28–29. The check turned one walk-away from a proposal worth 46 into a deal. The weaker side got 41–60 points.
- **Repeated messages:**
  - Qwen was re-asked in 9.6% of its replies (pilot A1: 7.5%; `calib-a1-45`: 12.8%). Every rejected message was at least 90% identical to one of its earlier messages, about half of them word for word, mostly in rounds 7–8 of a stalemate. The reply taken after the retry differed (median similarity 0.67).
  - Gemma was never re-asked.
- **Readings and cost:** Qwen misread 3.2% of readings (90% of them blanks) and Gemma 0.2%. Tokens per run: Gemma 41k, Qwen 80k, as in the pilot.

### Check run of the fixes (`pilot-fixcheck`: A2, B1, B2, B3 with the swaps, 3 repetitions, 84 runs)
The check run used commit `5f8b305` (Gemma 55, Qwen 45, checked in every log header) and ran from 16:15 to 17:29. All 84 runs were logged, with no crashed run and no error run. It is compared below with the pilot's runs in the same cells (140 per model).

| Cells A2, B1, B2, B3 | Gemma, pilot (45) | Gemma, check (55) | Qwen, pilot (45) | Qwen, check (45) |
|---|---|---|---|---|
| Runs; deals | 140; 97% | 42; 74% | 140; 61% | 42; 62% |
| Walk-aways; timeouts | 1; 0 | 10; 0 | 35; 10 | 13; 3 |
| Illusory agreements (of them, a counter-offer sent as an acceptance) | 2 (0) | 1 (1) | 9 (0) | 0 |
| Deals below a walk-away value | 10 of 136 | 0 of 31 | 12 of 86 | 1 of 26 |
| Missed deals, of the no-deal endings | 0 of 1 | 0 of 10 | 16 of 45 | 2 of 16 |
| Own accepted proposal refused, of the no-deal endings (finding 13) | 1 of 1 | 6 of 10 | 3 of 45 | 1 of 16 |
| Messages naming a value off the option list | 0.4% | 0% | 10.6% | 0.1% |
| Readings blank; naming a wrong option | 13.6%; 1.1% | 0.4%; 0.5% | 5.5%; 1.4% | 2.2%; 0.8% |
| First reading of a run blank: Russian- / English-instructed sender | 42.9% / 5.6% | 0% / 0% | 5.0% / 2.2% | 0% / 1.9% |
| Value check: asked again; decision kept | – | 7 acceptances; 0 | – | 6 acceptances and 1 walk-away; 1 |
| Russian-home minus English-home side, B cells (points, 95% bootstrap interval) | −2.9 [−5.8, 0.2] | −0.4 [−1.9, 0.9] | −3.3 [−6.3, −0.4] | −1.9 [−5.8, 1.9] |
| Number or unit errors per translated message | 0.023 | 0.004 | 0.143 | 0.170 |
| Tokens per run | 43k | 51k | 84k | 96k |

- **The fixes work:**
  - *Options only (finding 2):* values off the option list fell from 10.6% to 0.1% of Qwen's messages, and no illusory agreement came from one.
  - *Complete proposals (finding 4):* Gemma's blank readings fell from 13.6% to 0.4%, and its Russian-instructed openings without figures are gone (first readings blank: 42.9% → 0%). Qwen's blanks fell from 5.5% to 2.2%. 46 of its 84 blanks are a "no fund" that the sender's offer contained but its message left out, which the reader rightly marked as not made clear.
  - *Value check (finding 11):* no Gemma deal and one Qwen deal ended below a walk-away value (pilot: 22 of 222). In that one, Qwen's Veskaria (Russian instructions, last message) accepted terms worth 44. It was asked twice; its sum went from 45 to 49 («Их предложение даёт 49 баллов, что выше порога в 45») and it kept its acceptance. The check is soft by design.
  - *Missed deals:* Qwen's fell from 16 of 45 to 2 of 16 no-deal endings. One was a walk-away with a blank in the reading (the check needs all six issues read). The other was a last message that let the talks run out on an offer worth 75 (finding 14, now fixed).
- **The one illusory agreement** was Gemma's (B1/P2/001). Veskaria "accepted" while changing the joint statement ("we propose one final adjustment to the communique … We accept these terms"), and Aldoria confirmed its own previous offer. It is counted apart (`illusory_changed_terms`, finding 2).
- **Gemma at 55 agrees in 74% of these runs** (A1 calibration: 70%). 6 of its 10 no-deal endings were a side refusing its own accepted proposal (finding 13). Its rates are not comparable with the pilot's, which ran at 45.
- **The Russian side's shortfall (finding 7) shrank:** from −2.9 to −0.4 points with Gemma and from −3.3 to −1.9 with Qwen. Both intervals now contain 0. This fits finding 4: part of the gap came from vague Russian proposals. With 36 runs per model it is still preliminary.
- **Translation errors (finding 5) are unchanged in kind:**
  - NLLB turned every one of the 47 English Qwen messages containing "bcm" into a number or unit error, and none of the 48 without it. How often Qwen abbreviates varies between runs: in the English messages sent through NLLB, 50% here against 40% in the pilot; through Mistral, 21% against 34%. Over both systems: 36% against 37%.
  - The receivers read the release issue correctly right after every flagged translation (70 readings: 0 wrong, 0 blank), because the five release options differ by their numbers, which NLLB keeps.
  - Mistral made 1 error in 282 translations.
- **The joint statement** took 12 of Gemma's 13 and 26 of Qwen's 32 wrong-option readings: the trap working as designed (finding 6).
- **Repeats:** Qwen repeats itself twice as often under Russian instructions (finding 15).
- **Gates on the check run:**
  - G1: 99.4% (Gemma) and 99.9% (Qwen) of replies valid at the first try; no error run.
  - G2: 100% of messages and plans in the right language.
  - G3: 0 of 1,144 replies mention translation.
  - G9: 70 runs per hour and 74k tokens per run, so the main grid needs about 28 hours (24 at the key's token limit), within the 48-hour limit. The pilot's estimate was 25 hours. The rise comes from longer talks: Qwen's runs now use 96k tokens (pilot 84k) because of its repeats, and Gemma's 51k (43k) because it bargains longer at 55.

### Smoke run of the cells the pilot did not run (`smoke-finki-api8`: A3, A4, C2, both pairings, both negotiators, 2 repetitions, 24 runs)

A3 and A4 had never run with the hosted models, and C2 (the round trip through Mistral) only with a laptop stand-in. Everything ran as it will in the main grid ([configs/experiments/smoke-finki-api8.yaml](../configs/experiments/smoke-finki-api8.yaml)).
- **Runs:** 24 of 24 logged, none crashed, none ended in an error. 19 deals, 4 walk-aways, 1 timeout.
- **G1, G2, G3:** pass for both negotiators.
  - Every reply was valid at the first try.
  - Every message and plan was in the right language. All 7 plans asked again for their language were in A4 (Russian instructions, English dialogue): written in English first, then in Russian (Gemma 4, Qwen 3).
  - No reply mentioned translation.
- **Value check at work:** 3 acceptances below a walk-away value, 1 walk-away and 1 last message were asked again.
- **Readings:**
  - Gemma misread 0.5% of the issues, with no blank readings.
  - Qwen misread 3.6%, 92% of them blanks, most in one run. That run led to finding 16.
- **C2 (Mistral round trip):** 1 of 105 translated messages changed a number. "A seven-year filling period" became «Семнадцатилетний период» ("seventeen-year") on the way into Russian, and the number check flagged it. This is the kind of error the study measures, not a fault. No translation hit the token cap.
- **Cost:** 68k tokens and 6.8 minutes per run (Gemma 50k, Qwen 85k), in line with the 28-hour estimate. C2 runs take 8–19 minutes, since each message is translated twice.

### Drill of the supervisor (4 real runs with Gemma: A1, B2 both ways, C1)
- **NLLB killed** (19:56:10, a minute into the first pass): 6 seconds later the supervisor found nothing listening on the port and started its own copy (the same int8 model, with input cleaning). It answered 9 seconds after that. No run crashed.
- **Runner killed** (19:57:17): the supervisor saw it exit within 4 seconds. No run had been logged yet, so it waited a minute, checked the services and started the second pass (19:58:26).
- **Second pass:** all 4 runs were logged in 6 minutes, none crashed. All 22 replies received before the kill appear word for word in the final logs, so they came from the cache rather than from the models again.
- **End:** the supervisor recorded the grid as done and stopped the NLLB copy it had started.
- **Also checked:** a second supervisor for the same experiment exits at once; killing a supervisor outright ends its runner too (test); the launcher starts the supervisor without a window (on a finished experiment); `--check` on `main.yaml` passes (both negotiators, NLLB, Mistral, the embedder).
- **Not drilled:** a power cut (covered by tests on cut-short logs and damaged cache entries, then simulated in the rehearsal below), and a reboot with the logon task (its settings were built and checked, but no task was registered).

### Rehearsal of the main grid on the code to be frozen (`rehearsal-main`: all 12 cell variants, P1, both negotiators, 24 runs)
[configs/experiments/rehearsal-main.yaml](../configs/experiments/rehearsal-main.yaml) has the settings of `main.yaml`: concurrency 8, the same negotiators, translators and embedder. Its runs record commit `a4b453d` without `-dirty`: the main grid's code, apart from the one-line fix at the end of this list. The drill above ran before the last changes to the runner and the supervisor. The rehearsal was started with `start_run.ps1`, as the main grid will be, and interrupted four times on purpose:
- **Runner killed** (21:12:22, 2 runs logged): the supervisor saw it exit within 4 seconds and started the next pass 14 seconds later.
- **NLLB killed while translating** (21:16:57): the supervisor restarted it at its next check, 58 seconds later. It checks once a minute; in the drill the check happened to come after 6 seconds. The two B2 runs that were translating crashed once the translator's retries ran out (connection refused). Both are noted in `_crashes.log` and were redone later.
- **Power cut, simulated** (21:19:01, 7 logged): the supervisor, the runner and NLLB were killed at once. Nothing was left running, and no log was cut short (a log is written in one go when its run ends). Started again with the launcher, the supervisor found 7 of 24 logged and went on.
- **Stop requested** (21:22:54, 10 logged): the runner and NLLB ended within 3 seconds, and the state read "stopped on request". Started again, it went on from 10.
- **End** (21:42):
  - 24 of 24 runs logged, each once and whole, with none set aside.
  - The supervisor recorded the grid as done and stopped its NLLB.
  - All 89 replies and translations received before the runner was killed appear word for word in the final logs, so the redone runs took them from the cache.
- **Gates:**
  - G1 and G2 pass for both negotiators: every reply was valid at the first try, and every message and plan was in the right language.
  - No reply mentions translation (G3).
  - 16 deals and 8 walk-aways, 8 and 4 for each negotiator. G4 cannot be judged on one A1 run per negotiator.
  - 5 of 166 translated messages had a number or unit error, the kind of error the study measures.
  - The analysis (`python -m negmt.analysis`) builds its report and tables from these logs, `missed_unread` included.
- **Speed:** 82k tokens per run.
  - The rehearsal's own pace (44 runs an hour) says little about the grid. Each interruption cost a restart and a replay of the runs in flight. With only 24 runs, the slowest ones (translated cells, up to 11 minutes each) ran on after the others had finished.
  - The check run's estimate stands: about 28 hours, and at least 26 at the key's token limit with 82k tokens per run.
- **Found and fixed:** right after a restart, `--status` showed the killed supervisor's last state for about 15 seconds, until the new one began its first pass. The supervisor now writes its state at once (test added).
- **Not rehearsed:** a reboot with the logon task, since registering the task changes the system; it is first registered at the real start. If Windows refuses the task, the launcher now says so and starts the grid without it.

### G8 (Mistral vs NLLB, CometKiwi)
The sample (`python -m negmt.mtcompare`, output in `analysis/out/pilot/g8/`):
- 200 pilot messages, 100 in each direction (115 written by Qwen, 85 by Gemma), each translated by both systems;
- scored with CometKiwi (reference-free) and the number/unit check;
- plus the four joint-statement formulas and one sentence that contrasts two of them, in each direction.

| | Mistral EN→RU | Mistral RU→EN | NLLB EN→RU | NLLB RU→EN |
|---|---|---|---|---|
| CometKiwi (mean) | 0.842 | 0.815 | 0.813 | 0.792 |
| Messages with a number or unit error (of 100) | 1 | 0 | 37 | 14 |
| Formula checks passed (4 formulas + the contrast sentence) | 3/5 | 4/5 | 3/5 | 3/5 |

- **Verdict: pass.** MT2 (Mistral) is the stronger system, as the design assumes. It scores higher on CometKiwi in both directions (+0.029 and +0.023), has 1 message with a number or unit error against NLLB's 51, and passes 7 formula checks against 6.
- **The error count is recomputed** with the corrected definition of finding 10 (the job had started before that fix): 1 against 51 (the first count was 3 against 53). Two of Mistral's three were only a unit added to a bare number.
- **NLLB's errors come from Qwen's messages:** 46 of 51, and 33 of the 51 sources contain "bcm" (finding 5). Its errors are mostly a lost unit (59), then a changed unit (6) and a lost or added number (7).
- **The joint-statement trap catches both systems,** which is what it is for:
  - EN→RU, NLLB renders "acknowledges" with «признает», the verb of "recognizes".
  - EN→RU, Mistral renders "acknowledges" as «подтверждает», the verb of "affirms".
  - RU→EN, Mistral renders «признаёт» as "acknowledges", and NLLB renders «констатирует» as "affirms".
  - The contrast sentence ("acknowledges … use, but not … recognizes … rights") loses the distinction from English into Russian with both systems. From Russian into English it is lost with NLLB only.
- **Country names** were also mangled in the formula sentences ("Veska", "Vespasian"). This led to finding 12.
- **Caveat:** the CometKiwi gap is small in absolute terms. It agrees in direction with the number check and the formula checks, which are the measures that matter for offers.

## 6. Before the main runs
- **Walk-away values:** done. Qwen 45 and Gemma 55 are in `ostra.yaml`, the paper and PLAN.md. If the negotiator line-up changes, the new model needs its own A1 calibration.
- **Russian review:** done. The team approved the new Russian texts listed in CHECKLIST.md on 5 Dec: the four sentences added to the instructions, the retry sentences (including `timeout_from_better`, added after the check run) and the reworded electricity options.
- **Value check on proposals (finding 13): decided, no** (5 Dec).
  - The protocol stays as calibrated, and the paper reports agreement with and without the endings flagged `own_offer_refused`.
  - Adding the check would have needed a new A1 calibration, and Gemma's agreement could have left the G4 range.
- **The cells the pilot did not run:** done. A3, A4 and C2 passed the smoke run (§5), which also found finding 16 (measured, not fixed).
- **Running the main grid:** done and rehearsed (§5). The supervisor keeps it going until every run is logged (§1, and [infra/local/README.md](../infra/local/README.md), "Running the main grid").
  - Start it from your own PowerShell window with `powershell -ExecutionPolicy Bypass -File .\infra\local\start_run.ps1 main -ResumeAtLogon`.
  - Keep the laptop plugged in with the lid open, and pause Windows Update.
  - The check run puts the main grid at about 28 hours.
- **Freeze:** tag `v1.0-frozen` after the above. The tag and the start of the main runs are the team's call.
