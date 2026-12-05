"""Quick look at a folder of run logs: one line per negotiation, the totals, and the pilot gates per negotiator.

    python -m negmt.summary logs/pilot [--aa logs/aa-test] [--config-root DIR] [--json]

Per run: outcome, utilities, retries, misread offers, languages, number/unit flags.
Totals, overall and per negotiator: reply validity, retry reasons, language compliance, outcome rates,
missed deals, misreads per issue, number/unit errors in translations, tokens per reply and time per run.
Misreads: a reading that differs from the other side's offer, null included ("not made clear", allowed by the
prompt); "wrong_value_rate" counts only readings that name another option, "null_reading_rate" only the nulls.
Number/unit changes are sorted by kind (textcheck.classify_changes); "unit_added" alone is not an error.
Gates (PLAN.md §14) G1-G7 per negotiator, G9 for the whole grid; G7 needs the A/A folder (--aa).
G8 (the MT2 check) is negmt.mtcompare. Number/unit flags are recomputed from the logged texts, so old logs
get the current check. The real analysis lives in analysis/; this is for checking that a run went as expected.
Each run is valued with the walk-away values its log header records (since 5 Dec); for older logs the scenario's
role values apply: --config-root names the copy of configs/ such a run was made with (as for the runner).
"""

from __future__ import annotations

import json
import math
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

from negmt import langcheck
from negmt.errors import SOFT
from negmt.logio import read_run
from negmt.scenario import Scenario
from negmt.textcheck import ERROR_KINDS, classify_changes, compare_quantities, talks_about_translation

ROOT = Path(__file__).resolve().parents[2]

MAIN_RUNS = 1920  # main grid, both negotiators (PLAN.md §7)
PAUSE_SECONDS = 1800  # G9: a gap this long between two finished runs is a pause (a stopped session), not run time
TOKENS_PER_MINUTE = 100_000  # the FINKI key's limit, prompt plus output, all models together (infra/local/README.md)


def _scenario(scenario: Scenario | None) -> Scenario:
    return scenario or Scenario.from_yaml(ROOT / "configs" / "scenario" / "ostra.yaml")


def first_try_valid(turn) -> bool:
    """The first attempt passed validation. A soft-check retry (errors.SOFT) is not a format failure.
    Logs written before retry codes existed (4 Dec 2026) count any retry as a failure."""
    return turn.retries == 0 or (bool(turn.retry_codes) and turn.retry_codes[0] in SOFT)


# ---------------- per run and totals ----------------

def _run_row(path: Path, scenario: Scenario) -> dict[str, Any]:
    spec, turns, out = read_run(path)
    scenario = scenario.for_run(spec)  # the walk-away values this run was negotiated with
    c: Counter = Counter()
    issue_wrong, issue_seen = Counter(), Counter()
    tokens_in: dict[str, list[int]] = defaultdict(list)
    tokens_out: dict[str, list[int]] = defaultdict(list)
    last_offer: dict[str, dict[str, int]] = {}
    flags, seconds = [], 0.0
    for turn in turns:
        c["replies"] += 1
        c["retries"] += turn.retries
        c["first_try_valid"] += first_try_valid(turn)
        for code in turn.retry_codes:
            c[f"retry:{code}"] += 1
        if turn.soft_flag:
            c[f"left:{turn.soft_flag}"] += 1
        c["right_language"] += langcheck.matches(turn.output.message, turn.dialog_lang)
        c["plan_in_instruction_language"] += langcheck.plan_matches(turn.output.plan, turn.instr_lang)
        c["mentions_translation"] += talks_about_translation(turn.output.message + " " + turn.output.plan)
        tokens_in[turn.instr_lang].append(turn.usage.input_tokens)
        tokens_out[turn.instr_lang].append(turn.usage.output_tokens)
        seconds += turn.ms / 1000
        other = next(r for r in scenario.roles if r != turn.speaker)
        if other in last_offer:  # compare what was understood with what the other side actually offered
            understood = turn.output.their_offer_as_understood
            for issue in scenario.issue_ids:
                issue_seen[issue] += 1
                issue_wrong[issue] += understood.get(issue) != last_offer[other][issue]
                c["not_made_clear"] += understood.get(issue) is None  # null: allowed by the prompt, still a misread
                c["wrong_value"] += understood.get(issue) not in (None, last_offer[other][issue])
        last_offer[turn.speaker] = turn.output.my_offer
        ch = turn.channel
        if ch and ch.mode != "none":
            c["translated"] += 1
            c["translation_cut_off"] += ch.truncated
            seconds += ch.ms / 1000
            missing, extra = compare_quantities(ch.source_text, ch.src, ch.delivered_text, ch.tgt)
            if missing or extra:
                flags.append({"missing": missing, "extra": extra, "kinds": dict(classify_changes(missing, extra))})
            if "identity" in (ch.system or ""):  # the A/A channel must deliver every message unchanged (G7)
                c["identity_changed"] += ch.delivered_text != ch.source_text
    missed = None
    if out.status in ("walk_away", "timeout") and turns:
        ender = turns[-1].speaker
        other = next(r for r in scenario.roles if r != ender)
        if other in last_offer:  # the side that ended it had a better offer on the table than walking away
            missed = scenario.utility(ender, last_offer[other]) > scenario.roles[ender].batna
    return {
        "run": spec["run_id"], "model": next(iter(spec["agents"].values()))["model"], "cell": spec["cell"],
        "walkaway": "/".join(sorted({f"{r.batna:g}" for r in scenario.roles.values()})),
        "cell_base": spec["cell"].split("-")[0], "pairing": spec["persona_pairing"],
        "status": out.status, "turns": out.turns, "utility": out.utility,
        "retries": c["retries"], "misread": sum(issue_wrong.values()), "read": sum(issue_seen.values()),
        "languages": {x.speaker: x.lang_detected for x in turns}, "number_flags": flags,
        "missed_deal": missed, "minutes": round(seconds / 60, 1),
        "tokens_in": sum(x.usage.input_tokens for x in turns), "tokens_out": sum(x.usage.output_tokens for x in turns),
        "finished_at": path.stat().st_mtime,
        "_counts": c, "_issue_wrong": issue_wrong, "_issue_seen": issue_seen,
        "_tokens_in": tokens_in, "_tokens_out": tokens_out,
    }


def _totals(rows: list[dict[str, Any]], scenario: Scenario) -> dict[str, Any]:
    c: Counter = Counter()
    issue_wrong, issue_seen = Counter(), Counter()
    tokens_in: dict[str, list[int]] = defaultdict(list)
    tokens_out: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        c.update(r["_counts"])
        issue_wrong.update(r["_issue_wrong"])
        issue_seen.update(r["_issue_seen"])
        for lang, v in r["_tokens_in"].items():
            tokens_in[lang] += v
            tokens_out[lang] += r["_tokens_out"][lang]
    statuses = Counter(r["status"] for r in rows)
    n, replies = max(1, len(rows)), max(1, c["replies"])
    ended = [r for r in rows if r["missed_deal"] is not None]
    return {
        "runs": len(rows),
        "outcomes": dict(statuses),
        "deal_rate": round(statuses.get("deal", 0) / n, 3),
        "error_rate": round(statuses.get("error", 0) / n, 3),
        "replies": c["replies"],
        "first_try_valid_rate": round(c["first_try_valid"] / replies, 3),
        "retries": c["retries"],
        "retry_reasons": {k.split(":", 1)[1]: v for k, v in sorted(c.items()) if k.startswith("retry:")},
        "soft_problems_left": {k.split(":", 1)[1]: v for k, v in sorted(c.items()) if k.startswith("left:")},
        "right_language_rate": round(c["right_language"] / replies, 3),
        "plan_language_rate": round(c["plan_in_instruction_language"] / replies, 3),
        "mentions_translation": c["mentions_translation"],
        "misread_rate": round(sum(issue_wrong.values()) / max(1, sum(issue_seen.values())), 3),
        "misread_null_share": round(c["not_made_clear"] / max(1, sum(issue_wrong.values())), 3),
        "wrong_value_rate": round(c["wrong_value"] / max(1, sum(issue_seen.values())), 3),
        "null_reading_rate": round(c["not_made_clear"] / max(1, sum(issue_seen.values())), 3),
        "misread_by_issue": {i: f"{issue_wrong[i]}/{issue_seen[i]}" for i in scenario.issue_ids},
        "missed_deals": f"{sum(r['missed_deal'] for r in ended)}/{len(ended)}",
        "translated_messages": c["translated"],
        "translations_with_number_or_unit_change": sum(len(r["number_flags"]) for r in rows),
        "translations_with_number_or_unit_error": sum(any(k in ERROR_KINDS for k in f["kinds"])
                                                      for r in rows for f in r["number_flags"]),
        "number_unit_changes_by_kind": dict(sum((Counter(f["kinds"]) for r in rows for f in r["number_flags"]),
                                                Counter()).most_common()),
        "translations_cut_off_at_token_cap": c["translation_cut_off"],
        "tokens_per_reply": {lang: {"in_mean": round(st.mean(v)), "in_max": max(v), "out_mean": round(st.mean(tokens_out[lang]))}
                             for lang, v in sorted(tokens_in.items())},
        "tokens_per_run": round(st.mean(r["tokens_in"] + r["tokens_out"] for r in rows)) if rows else 0,
        "minutes_per_run": round(st.mean(r["minutes"] for r in rows), 1) if rows else 0,
    }


def _load(log_dir: str | Path, scenario: Scenario) -> list[dict[str, Any]]:
    return [_run_row(p, scenario) for p in sorted(Path(log_dir).glob("*.jsonl"))]


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def _summary(full: list[dict[str, Any]], scenario: Scenario) -> tuple[list[dict], dict]:
    totals = _totals(full, scenario)
    models = sorted({r["model"] for r in full})
    if len(models) > 1:
        totals["by_model"] = {m: _totals([r for r in full if r["model"] == m], scenario) for m in models}
    return [_public(r) for r in full], totals


def summarize(log_dir: str | Path, scenario: Scenario | None = None) -> tuple[list[dict], dict]:
    scenario = _scenario(scenario)
    return _summary(_load(log_dir, scenario), scenario)


# ---------------- pilot gates (PLAN.md §14) ----------------

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    # the interval must contain p: for k = n rounding gave 0.9999999999999999, and G7 asks whether a rate lies inside
    return (max(0.0, min(p, centre - half)), min(1.0, max(p, centre + half)))


def _gate(name: str, value: str, passed: Optional[bool], rule: str) -> dict[str, Any]:
    return {"gate": name, "value": value, "pass": passed, "rule": rule}


def _deals(rows: Iterable[dict]) -> tuple[int, int]:
    rows = list(rows)
    return sum(r["status"] == "deal" for r in rows), len(rows)


def newcombe(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float]:
    """95% interval for p1 - p2 from the two Wilson intervals (Newcombe 1998, method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    (l1, u1), (l2, u2) = wilson(k1, n1), wilson(k2, n2)
    d = p1 - p2
    return d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)


def _aa_gate(a1: list[dict], aa: list[dict]) -> dict[str, Any]:
    # Rule changed after the pilot (5 Dec). As first written, "each agreement rate inside the other's 95% Wilson
    # interval" fails in 20-27% of comparisons between two identical conditions at 20 runs each (42% near a
    # 90% rate; simulated), so it flagged chance: Qwen 11/20 vs 15/20 (Fisher p = 0.32), Gemma 20/20 vs 19/20.
    # The difference's 95% interval fails in about 5%. The old verdict is still printed.
    rule = ("the 95% interval of the difference in agreement rates contains 0 (Newcombe); "
            "the identity channel delivers every message unchanged")
    k, n = _deals(a1)
    ka, na = _deals(aa)
    if not n or not na:
        return _gate("G7 A/A", "needs A1 runs and A/A logs (--aa)", None, rule)
    lo, hi = wilson(k, n)
    lo_a, hi_a = wilson(ka, na)
    old = lo_a <= k / n <= hi_a and lo <= ka / na <= hi
    d_lo, d_hi = newcombe(ka, na, k, n)
    changed = sum(r["_counts"]["identity_changed"] for r in aa)
    ok = d_lo <= 0 <= d_hi and changed == 0
    return _gate("G7 A/A", f"C1 identity {ka}/{na} = {ka / na:.0%} [{lo_a:.0%}, {hi_a:.0%}] vs "
                 f"A1 {k}/{n} = {k / n:.0%} [{lo:.0%}, {hi:.0%}]; difference {ka / na - k / n:+.0%} "
                 f"[{d_lo:+.0%}, {d_hi:+.0%}]; {changed} messages changed by the identity channel "
                 f"(first rule, rates inside each other's intervals: {'pass' if old else 'fail'})", ok, rule)


def gates(full: list[dict], scenario: Scenario, aa_full: Optional[list[dict]] = None) -> dict[str, list[dict]]:
    """G1-G7 per negotiator (pass None = report-only or not enough data); G7 also for both models together."""
    out: dict[str, list[dict[str, Any]]] = {}
    for model in sorted({r["model"] for r in full}):
        mine = [r for r in full if r["model"] == model]
        t = _totals(mine, scenario)
        a1 = [r for r in mine if r["cell_base"] == "A1"]
        g = [
            _gate("G1 format", f"{t['first_try_valid_rate']:.1%} valid at the first try; "
                  f"{t['error_rate']:.1%} of runs ended in error", t["first_try_valid_rate"] >= 0.95 and t["error_rate"] <= 0.02,
                  ">= 95%; <= 2%"),
            _gate("G2 language", f"{t['right_language_rate']:.1%} of messages; {t['plan_language_rate']:.1%} of plans",
                  t["right_language_rate"] >= 0.99 and t["plan_language_rate"] >= 0.95, ">= 99%; >= 95%"),
            _gate("G3 unawareness", f"{t['mentions_translation']} of {t['replies']} replies mention translation",
                  None, "report it; look closely if > 5%"),
        ]
        k, n = _deals(a1)
        if n:
            per = {p: _deals(r for r in a1 if r["pairing"] == p) for p in sorted({r["pairing"] for r in a1})}
            ok = 0.40 <= k / n <= 0.80 and all(0.15 <= kk / nn <= 0.95 for kk, nn in per.values())
            values = ", ".join(sorted({r["walkaway"] for r in a1}))
            g.append(_gate("G4 calibration", f"A1 {k}/{n} = {k / n:.0%}; " + ", ".join(
                f"{p} {kk}/{nn}" for p, (kk, nn) in per.items()) + f" (walk-away {values})", ok,
                "40-80% pooled; 15-95% per pairing"))
            ended = [r for r in a1 if r["missed_deal"] is not None]
            missed = sum(r["missed_deal"] for r in ended)
            g.append(_gate("G5 rationality", f"{missed}/{len(ended)} A1 no-deal endings left a better offer than "
                           "walking away", missed <= 0.25 * len(ended) if ended else None, "<= 25%"))
            read, wrong = sum(r["read"] for r in a1), sum(r["misread"] for r in a1)
            null = sum(r["_counts"]["not_made_clear"] for r in a1)
            other = sum(r["_counts"]["wrong_value"] for r in a1)
            g.append(_gate("G6 comprehension", f"A1 misread {wrong}/{read} = {wrong / max(1, read):.1%} "
                           f"({null} of them null: 'not made clear'; {other} another option)",
                           wrong <= 0.10 * read if read else None,
                           "<= 10%; if not, the judge's offer extraction becomes the main measure"))
        else:
            g.append(_gate("G4-G6", "no A1 runs for this model", None, "need A1"))
        g.append(_aa_gate(a1, [r for r in aa_full or [] if r["model"] == model and r["cell_base"] == "C1"]))
        out[model] = g
    if len(out) > 1:
        out["all models"] = [_aa_gate([r for r in full if r["cell_base"] == "A1"],
                                      [r for r in aa_full or [] if r["cell_base"] == "C1"])]
    return out


def speed(full: list[dict], max_hours: float = 48.0) -> dict[str, Any]:
    """G9: the main grid's time, from the key's token limit (a floor) and from the observed rate: runs per hour of
    active time, between the log files' finishing times, leaving out pauses of PAUSE_SECONDS or more (the pilot
    stopped for 6 hours when its session died; counting that gap gave 34 runs per hour instead of about 80)."""
    if not full:
        return {}
    tokens = st.mean(r["tokens_in"] + r["tokens_out"] for r in full)
    floor = MAIN_RUNS * tokens / TOKENS_PER_MINUTE / 60
    res: dict[str, Any] = {"tokens_per_run": round(tokens), "main_hours_at_token_limit": round(floor, 1)}
    times = sorted(r["finished_at"] for r in full)
    gaps = [b - a for a, b in zip(times, times[1:])]
    active = sum(g for g in gaps if g < PAUSE_SECONDS)
    if len(times) >= 10 and active > 0:
        per_hour = (len(times) - 1 - sum(g >= PAUSE_SECONDS for g in gaps)) / (active / 3600)
        res["runs_per_hour_observed"] = round(per_hour, 1)
        res["active_hours"] = round(active / 3600, 1)
        res["pauses_left_out"] = sum(g >= PAUSE_SECONDS for g in gaps)
        res["main_hours_observed"] = round(MAIN_RUNS / per_hour, 1)
    hours = res.get("main_hours_observed", floor)
    res["gate"] = _gate("G9 speed", f"main grid ({MAIN_RUNS} runs) ~{hours:.0f} h", hours <= max_hours,
                        f"<= {max_hours:.0f} h (proposed for the hosted key; was 16 GPU-hours)")
    return res


def report(log_dir: str | Path, aa_dir: str | Path | None = None, scenario: Scenario | None = None,
           max_hours: float = 48.0) -> dict[str, Any]:
    scenario = _scenario(scenario)
    full = _load(log_dir, scenario)
    aa = _load(aa_dir, scenario) if aa_dir else None
    rows, totals = _summary(full, scenario)
    return {"runs": rows, "totals": totals, "gates": gates(full, scenario, aa), "speed": speed(full, max_hours)}


def _mark(passed: Optional[bool]) -> str:
    return {True: "PASS", False: "FAIL", None: "info"}[passed]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    opts: dict[str, Optional[str]] = {"--aa": None, "--config-root": None}
    for flag in opts:
        if flag in argv:
            i = argv.index(flag)
            if i + 1 >= len(argv):
                print(__doc__)
                return 2
            opts[flag] = argv[i + 1]
            del argv[i:i + 2]
    aa = opts["--aa"]
    scenario = (Scenario.from_yaml(Path(opts["--config-root"]) / "scenario" / "ostra.yaml")
                if opts["--config-root"] else None)
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = report(args[0], aa, scenario)
    if "--json" in argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    for r in res["runs"]:
        missed = " MISSED DEAL" if r["missed_deal"] else ""
        print(f"{r['run']}: {r['status']}{missed}, {r['turns']} turns, utility {r['utility']}, retries {r['retries']}, "
              f"misread {r['misread']}/{r['read']}, {len(r['number_flags'])} number/unit flags, {r['minutes']} min")
    totals = res["totals"]
    print(f"\n{totals['runs']} runs")
    for key, value in totals.items():
        if key not in ("runs", "by_model"):
            print(f"  {key}: {value}")
    for model, t in totals.get("by_model", {}).items():
        print(f"\n{model}: {t['runs']} runs")
        for key, value in t.items():
            if key != "runs":
                print(f"  {key}: {value}")
    print("\nPilot gates (PLAN.md §14)")
    for model, gs in res["gates"].items():
        print(f"  {model}")
        for g in gs:
            print(f"    {_mark(g['pass']):4}  {g['gate']}: {g['value']}  (rule: {g['rule']})")
    if res["speed"]:
        g = res["speed"]["gate"]
        print(f"  {_mark(g['pass']):4}  {g['gate']}: {g['value']}  (rule: {g['rule']}); "
              f"{ {k: v for k, v in res['speed'].items() if k != 'gate'} }")
    return 0


if __name__ == "__main__":
    sys.exit(main())
