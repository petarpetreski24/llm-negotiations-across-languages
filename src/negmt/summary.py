"""Quick look at a folder of run logs: one line per negotiation, then the numbers the pilot gates use.

    python -m negmt.summary logs/smoke-local [--json]

Per run: outcome, utilities, retries, misread offers, languages, number/unit flags.
Totals (PLAN.md §14 gates): reply validity, language compliance, outcome rates, missed deals,
misreads per issue, number/unit errors in translations, tokens per reply and time per run.
Number/unit flags are recomputed from the logged texts, so old logs get the current check.
The real analysis lives in analysis/; this is for checking that a run went as expected.
"""

from __future__ import annotations

import json
import re
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

from negmt import langcheck
from negmt.logio import read_run
from negmt.scenario import Scenario
from negmt.textcheck import compare_quantities

ROOT = Path(__file__).resolve().parents[2]
_AWARE = re.compile(r"translat|interpret|перев[оеёа]д|переводч", re.I)


def summarize(log_dir: str | Path, scenario: Scenario | None = None) -> tuple[list[dict], dict]:
    scenario = scenario or Scenario.from_yaml(ROOT / "configs" / "scenario" / "ostra.yaml")
    rows: list[dict] = []
    t = defaultdict(int)
    issue_wrong, issue_seen = Counter(), Counter()
    tokens_in, tokens_out = defaultdict(list), defaultdict(list)
    for path in sorted(Path(log_dir).glob("*.jsonl")):
        spec, turns, out = read_run(path)
        last_offer: dict[str, dict[str, int]] = {}
        flags, misread, read = [], 0, 0
        seconds = 0.0
        for turn in turns:
            t["replies"] += 1
            t["retries"] += turn.retries
            t["first_try_valid"] += turn.retries == 0
            t["right_language"] += langcheck.matches(turn.output.message, turn.dialog_lang)
            t["plan_in_instruction_language"] += langcheck.matches(turn.output.plan, turn.instr_lang)
            t["mentions_translation"] += bool(_AWARE.search(turn.output.message + " " + turn.output.plan))
            tokens_in[turn.instr_lang].append(turn.usage.input_tokens)
            tokens_out[turn.instr_lang].append(turn.usage.output_tokens)
            seconds += turn.ms / 1000
            other = next(r for r in scenario.roles if r != turn.speaker)
            if other in last_offer:  # compare what was understood with what the other side actually offered
                understood = turn.output.their_offer_as_understood
                for issue in scenario.issue_ids:
                    issue_seen[issue] += 1
                    read += 1
                    if understood.get(issue) != last_offer[other][issue]:
                        issue_wrong[issue] += 1
                        misread += 1
            last_offer[turn.speaker] = turn.output.my_offer
            c = turn.channel
            if c and c.mode != "none":
                t["translated"] += 1
                seconds += c.ms / 1000
                missing, extra = compare_quantities(c.source_text, c.src, c.delivered_text, c.tgt)
                if missing or extra:
                    flags.append({"missing": missing, "extra": extra})
        t["translated_flagged"] += len(flags)
        missed = None
        if out.status in ("walk_away", "timeout") and turns:
            ender = turns[-1].speaker
            other = next(r for r in scenario.roles if r != ender)
            if other in last_offer:
                value = scenario.utility(ender, last_offer[other])
                missed = value > scenario.roles[ender].batna
                t["no_deal_with_offer"] += 1
                t["missed_deals"] += missed
        rows.append({
            "run": spec["run_id"], "status": out.status, "turns": out.turns, "utility": out.utility,
            "retries": sum(x.retries for x in turns), "misread": misread, "read": read,
            "languages": {x.speaker: x.lang_detected for x in turns}, "number_flags": flags,
            "missed_deal": missed, "minutes": round(seconds / 60, 1),
            "tokens_in": sum(x.usage.input_tokens for x in turns), "tokens_out": sum(x.usage.output_tokens for x in turns),
        })
    statuses = Counter(r["status"] for r in rows)
    n = max(1, len(rows))
    replies = max(1, t["replies"])
    totals = {
        "runs": len(rows),
        "outcomes": dict(statuses),
        "deal_rate": round(statuses.get("deal", 0) / n, 3),
        "replies": t["replies"],
        "first_try_valid_rate": round(t["first_try_valid"] / replies, 3),
        "retries": t["retries"],
        "right_language_rate": round(t["right_language"] / replies, 3),
        "plan_language_rate": round(t["plan_in_instruction_language"] / replies, 3),
        "mentions_translation": t["mentions_translation"],
        "misread_rate": round(sum(issue_wrong.values()) / max(1, sum(issue_seen.values())), 3),
        "misread_by_issue": {i: f"{issue_wrong[i]}/{issue_seen[i]}" for i in scenario.issue_ids},
        "missed_deals": f"{t['missed_deals']}/{t['no_deal_with_offer']}",
        "translated_messages": t["translated"],
        "translations_with_number_or_unit_change": t["translated_flagged"],
        "tokens_per_reply": {lang: {"in_mean": round(st.mean(v)), "in_max": max(v), "out_mean": round(st.mean(tokens_out[lang]))}
                             for lang, v in sorted(tokens_in.items())},
        "minutes_per_run": round(st.mean(r["minutes"] for r in rows), 1) if rows else 0,
    }
    return rows, totals


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows, totals = summarize(args[0])
    if "--json" in argv:
        print(json.dumps({"runs": rows, "totals": totals}, ensure_ascii=False, indent=1))
        return 0
    for r in rows:
        missed = " MISSED DEAL" if r["missed_deal"] else ""
        print(f"{r['run']}: {r['status']}{missed}, {r['turns']} turns, utility {r['utility']}, retries {r['retries']}, "
              f"misread {r['misread']}/{r['read']}, {len(r['number_flags'])} number/unit flags, {r['minutes']} min")
    print(f"\n{totals['runs']} runs")
    for key, value in totals.items():
        if key != "runs":
            print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
