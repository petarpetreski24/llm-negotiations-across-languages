"""Run logs -> four flat tables, one row per run / offer / issue reading / translated message.

Everything later (statistics, figures, the judge's input) reads these tables, never the logs.
All values are computed from the logged replies and the scenario's true score tables, so a
change in a metric definition applies to old logs too.

- runs:      outcome, utilities, rounds, RU-home side, missed deal, counts of misreads and flags
- offers:    each side's `my_offer` every turn, its utility to both sides and its DANS move type
- readings:  each `their_offer_as_understood` entry against what the other side actually offered:
             "misread" = any difference, "missing" = a null ("not made clear"), "wrong" = another option.
             Nulls follow the sender's vagueness more than the reader's understanding (pilot: Gemma under
             Russian instructions often opened without figures), so report "wrong" and "missing" too.
- messages:  every message that went through a translator, with the number-and-unit check;
             (run_id, turn) is the key the judge's and the reviewer's labels join on
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd

from negmt.logio import read_run
from negmt.scenario import Scenario
from negmt.textcheck import ERROR_KINDS, classify_changes, compare_quantities

ROOT = Path(__file__).resolve().parents[3]
SCENARIO_PATH = ROOT / "configs" / "scenario" / "ostra.yaml"

# DANS move types (Hindriks, Jonker & Tykhonov): change in the mover's own utility and in the
# other side's utility between the mover's previous offer and its new one.
MOVES = ("silent", "nice", "fortunate", "selfish", "concession", "unfortunate")


def move_type(d_self: float, d_other: float) -> str:
    if d_self == 0 and d_other == 0:
        return "silent"
    if d_self == 0 and d_other > 0:
        return "nice"
    if d_self > 0 and d_other > 0:
        return "fortunate"
    if d_self > 0:
        return "selfish"  # own utility up, other's same or down
    if d_self < 0 and d_other > 0:
        return "concession"
    return "unfortunate"  # own utility same or down, other's down (or own down, other's same)


def lose_lose_options(scenario: Scenario) -> dict[str, set[int]]:
    """Per issue, the options another option beats for BOTH sides (agreeing on one wastes value)."""
    roles = list(scenario.roles)
    out: dict[str, set[int]] = {}
    for issue in scenario.issues:
        pts = [[issue.points[r][k] for r in roles] for k in range(issue.n_options)]
        out[issue.id] = {k for k in range(issue.n_options)
                         if any(all(o[i] > pts[k][i] for i in range(len(roles))) for o in pts)}
    return out


@dataclass
class Tables:
    runs: pd.DataFrame
    offers: pd.DataFrame
    readings: pd.DataFrame
    messages: pd.DataFrame

    def save(self, out_dir: str | Path) -> None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        for name in ("runs", "offers", "readings", "messages"):
            getattr(self, name).to_csv(out / f"{name}.csv", index=False, encoding="utf-8")


def _log_files(paths: Iterable[str | Path]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        files.extend(sorted(p.glob("*.jsonl")) if p.is_dir() else [p])
    return files


def load(paths: str | Path | Iterable[str | Path], scenario: Scenario | None = None) -> Tables:
    scenario = scenario or Scenario.from_yaml(SCENARIO_PATH)
    if isinstance(paths, (str, Path)):
        paths = [paths]
    roles = list(scenario.roles)
    other_of = {roles[0]: roles[1], roles[1]: roles[0]}
    lose_lose = lose_lose_options(scenario)
    frontier_joint = max(sum(d.utility.values()) for d in scenario.pareto_frontier())
    runs, offers, readings, messages = [], [], [], []

    for path in _log_files(paths):
        spec, turns, out = read_run(path)
        agents = spec["agents"]
        cell = spec["cell"]
        base = cell.split("-")[0]
        langs = {r: agents[r]["instr_lang"] for r in roles}
        ru_home = next((r for r in roles if langs[r] == "ru" and langs[other_of[r]] == "en"), None)
        model = agents[roles[0]]["model"]
        run_sc = scenario.for_run(spec)  # the walk-away values this run was negotiated with
        key = {"run_id": spec["run_id"], "experiment": spec["experiment"], "model": model, "cell": cell,
               "cell_base": base, "swap": cell.endswith("-swap"), "pairing": spec["persona_pairing"]}

        last_offer: dict[str, dict[str, int]] = {}
        prev_util: dict[str, tuple[int, int]] = {}
        incoming: dict[str, dict] = {}  # speaker -> facts about the last message it received
        n_read = n_wrong = n_other = n_flagged = n_errors = n_translated = 0
        last_reading_wrong: dict[str, bool] = {}
        accepts: dict[str, tuple] = {}  # speaker -> (accepted terms, its reading, its previous offer) at its last accept
        accepted_own = False  # the next-to-last turn accepted exactly the last speaker's own latest proposal
        for i, t in enumerate(turns):
            s, o = t.speaker, other_of[t.speaker]
            mine = t.output.my_offer
            u_self, u_other = scenario.utility(s, mine), scenario.utility(o, mine)
            row = {**key, "turn": t.turn, "round": t.round, "speaker": s, "persona": agents[s]["persona"],
                   "instr_lang": t.instr_lang, "dialog_lang": t.dialog_lang, "ru_home": s == ru_home,
                   "u_self": u_self, "u_other": u_other, "decision": t.output.decision, "move": None,
                   "d_self": None, "d_other": None}
            if s in prev_util:
                ds, do = u_self - prev_util[s][0], u_other - prev_util[s][1]
                row.update(move=move_type(ds, do), d_self=ds, d_other=do)
            prev_util[s] = (u_self, u_other)
            offers.append(row)

            if o in last_offer:  # what s understood of o's latest offer vs what o actually offered
                inc = incoming.get(s, {})
                wrong_any = False
                for issue in scenario.issue_ids:
                    understood = t.output.their_offer_as_understood.get(issue)
                    actual = last_offer[o][issue]
                    wrong = understood != actual
                    wrong_any |= wrong
                    n_read += 1
                    n_wrong += wrong
                    n_other += understood is not None and wrong
                    readings.append({**key, "turn": t.turn, "round": t.round, "reader": s, "issue": issue,
                                     "actual": actual, "understood": understood, "missing": understood is None,
                                     "misread": wrong, "wrong": understood is not None and wrong,
                                     "translated": inc.get("translated", False),
                                     "incoming_flagged": inc.get("flagged", False),
                                     "incoming_turn": inc.get("turn")})
                last_reading_wrong[s] = wrong_any
            if t.output.decision == "accept" and t.output.accepted_terms:
                accepts[s] = (t.output.accepted_terms, t.output.their_offer_as_understood or {}, last_offer.get(s))
                if i == len(turns) - 2 and turns[-1].speaker == o:
                    accepted_own = t.output.accepted_terms == last_offer.get(o)
            last_offer[s] = mine

            c = t.channel
            if c is not None:  # the message was delivered to o
                translated = c.mode != "none"
                flagged = False
                if translated:
                    missing, extra = compare_quantities(c.source_text, c.src, c.delivered_text, c.tgt)
                    flagged = bool(missing or extra)
                    kinds = classify_changes(missing, extra)
                    error = any(k in ERROR_KINDS for k in kinds)  # a unit added to a bare number alone is not one
                    n_translated += 1
                    n_flagged += flagged
                    n_errors += error
                    messages.append({**key, "turn": t.turn, "round": t.round, "sender": s, "mode": c.mode,
                                     "system": c.system, "src": c.src, "tgt": c.tgt,
                                     "source_text": c.source_text, "pivot_text": c.pivot_text,
                                     "delivered_text": c.delivered_text, "numbers_missing": "; ".join(missing),
                                     "numbers_extra": "; ".join(extra), "number_flag": flagged,
                                     "number_error": error, "change_kinds": "; ".join(sorted(kinds)),
                                     "ms": c.ms})
                incoming[o] = {"translated": translated, "flagged": flagged, "turn": t.turn}

        # missed deal: the talks ended without a deal although the other side's offer on the table
        # was worth more to the side that ended them than walking away
        missed = missed_after_misread = None
        ender = turns[-1].speaker if turns else None
        if out.status in ("walk_away", "timeout") and ender and other_of[ender] in last_offer:
            missed = scenario.utility(ender, last_offer[other_of[ender]]) > run_sc.roles[ender].batna
            missed_after_misread = bool(missed and last_reading_wrong.get(ender))
        # the value check adds up the ender's reading only when every issue is filled in, so a reading with blanks
        # lets a walk-away from a better offer through (smoke-finki-api8, 5 Dec: Qwen left four of six issues blank
        # after messages that restated only the release and "all the other terms", then walked away; with complete
        # readings no walk-away from a better offer was left in the check run)
        last_read = turns[-1].output.their_offer_as_understood if turns else {}
        missed_unread = bool(missed and any(last_read.get(i) is None for i in scenario.issue_ids))

        # an illusory agreement in which a side "accepted" terms that are neither its own reading of the other side's
        # offer nor its own previous offer is a new proposal sent as an acceptance, not a misunderstanding
        # (pilot-fixcheck, 5 Dec: "we propose one final adjustment to the communique ... We accept these terms").
        # A misreading leaves the accepted terms equal to the reading, and a side confirming its own proposal after
        # a garbled acceptance accepts its previous offer, so neither is counted here.
        changed_terms = out.status == "illusory" and any(
            any(reading.get(k) is not None and reading.get(k) != v for k, v in acc.items()) and acc != prev
            for acc, reading, prev in accepts.values())
        # a side that ends the talks right after the other side accepted its own latest proposal: it had proposed
        # terms it would not accept, usually worth no more than its walk-away value by its own table (pilot-fixcheck, 5 Dec:
        # Gemma at 55, "... + 7 (communique) = 54 балла. Стоп, по моим расчетам 54 < 55"; 6 of its 10 no-deal endings).
        # The value check leaves this walk-away alone, since it is right; the proposal was the mistake.
        own_offer_refused = out.status in ("walk_away", "timeout") and accepted_own
        deal = out.status == "deal"
        terms = next((v for v in out.terms.values() if v), None) if deal else None
        u = {r: float(out.utility.get(r, run_sc.roles[r].batna)) for r in roles}
        ru_u = u[ru_home] if ru_home else None
        en_u = u[other_of[ru_home]] if ru_home else None
        runs.append({
            **key, "rep": spec["rep"], "first_mover": spec["first_mover"], "ru_home_role": ru_home,
            "mt_system": spec["channel"].get("system"), "channel": spec["channel"]["mode"],
            "status": out.status, "deal": deal, "illusory": out.status == "illusory",
            "illusory_changed_terms": changed_terms, "own_offer_refused": own_offer_refused,
            "walk_away": out.status == "walk_away", "timeout": out.status == "timeout", "error": out.status == "error",
            "rounds": out.rounds, "turns": out.turns, "ender": ender,
            **{f"u_{r}": u[r] for r in roles}, "joint": out.joint,
            "efficiency": out.joint / frontier_joint if deal else None,
            "pareto_distance": out.pareto_distance, "nash_product": out.nash_product,
            "below_batna": ",".join(out.below_batna),
            "u_ru_home": ru_u, "u_en_home": en_u,
            "ru_share": ru_u / (ru_u + en_u) if deal and ru_home and (ru_u + en_u) else None,
            "lose_lose": (terms["monitoring"] in lose_lose["monitoring"]) if terms and "monitoring" in terms else None,
            "lose_lose_issues": sum(terms[i] in lose_lose[i] for i in terms) if terms else None,
            "missed_deal": missed, "missed_after_misread": missed_after_misread, "missed_unread": missed_unread,
            "readings": n_read, "misreads": n_wrong, "wrong_readings": n_other, "translated_messages": n_translated,
            "number_flags": n_flagged, "number_errors": n_errors, "retries": sum(t.retries for t in turns),
            # re-asks for a message repeating an earlier one: Qwen loops twice as often under Russian instructions
            "repeats": sum(t.retry_codes.count("repeated_message") for t in turns),
            "tokens_in": sum(t.usage.input_tokens for t in turns), "tokens_out": sum(t.usage.output_tokens for t in turns),
            "minutes": round(sum(t.ms + (t.channel.ms if t.channel else 0) for t in turns) / 60000, 2),
        })

    return Tables(pd.DataFrame(runs), pd.DataFrame(offers), pd.DataFrame(readings), pd.DataFrame(messages))


def concessions(offers: pd.DataFrame) -> pd.DataFrame:
    """Per run and side: first and last offer's own utility, total concession, slope per round, move counts."""
    if offers.empty:
        return pd.DataFrame()
    rows = []
    for (run, side), g in offers.groupby(["run_id", "speaker"], sort=False):
        g = g.sort_values("turn")
        slope = None
        if g["round"].nunique() > 1:
            x, y = g["round"].astype(float), g["u_self"].astype(float)
            slope = float(((x - x.mean()) * (y - y.mean())).sum() / ((x - x.mean()) ** 2).sum())
        moves = g["move"].value_counts()
        rows.append({**g.iloc[0][["run_id", "model", "cell", "cell_base", "pairing", "persona", "ru_home"]].to_dict(),
                     "side": side, "first": int(g["u_self"].iloc[0]), "last": int(g["u_self"].iloc[-1]),
                     "concession": int(g["u_self"].iloc[0] - g["u_self"].iloc[-1]), "slope": slope,
                     **{f"n_{m}": int(moves.get(m, 0)) for m in MOVES}})
    return pd.DataFrame(rows)


def reciprocity(offers: pd.DataFrame) -> pd.DataFrame:
    """Per run: correlation between one side's concession and the other side's next concession."""
    rows = []
    for run, g in offers.dropna(subset=["d_self"]).groupby("run_id", sort=False):
        g = g.sort_values("turn")
        conc = (-g["d_self"]).tolist()
        pairs = list(zip(conc[:-1], conc[1:]))  # consecutive moves alternate between the sides
        if len(pairs) >= 3:
            a, b = zip(*pairs)
            sa, sb = pd.Series(a, dtype=float), pd.Series(b, dtype=float)
            r = sa.corr(sb) if sa.std() > 0 and sb.std() > 0 else None
        else:
            r = None
        rows.append({"run_id": run, "cell_base": g["cell_base"].iloc[0], "model": g["model"].iloc[0], "reciprocity": r})
    return pd.DataFrame(rows)
