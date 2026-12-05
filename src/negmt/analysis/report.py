"""The paper's numbers from the tables: descriptives per cell, planned contrasts, models, error links.

Planned contrasts (PLAN.md §13), each per negotiator model and pooled over models, with Holm
correction across the contrasts of one measure:
    A1 vs A2, B1 vs B2, B1 vs B3, B2 vs B3, C1 vs A1, C2 vs A1
plus two regressions: the Block A 2x2 (instruction x dialogue language, A1-A4) and persona x
channel (does translation hurt Hawk-Dove talks more than Dove-Dove ones; A1, B2, B3).
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from negmt.analysis import stats
from negmt.analysis.tables import Tables, concessions, reciprocity

CONTRASTS = [("A1", "A2"), ("B1", "B2"), ("B1", "B3"), ("B2", "B3"), ("C1", "A1"), ("C2", "A1")]
# translation-attributable misreading: each MT cell against its same-language baseline (PLAN.md §9)
BASELINES = {"B2": ["A1", "A2"], "B3": ["A1", "A2"], "C1": ["A1"], "C2": ["A1"]}
BLOCK_A = {"A1": ("en", "en"), "A2": ("ru", "ru"), "A3": ("en", "ru"), "A4": ("ru", "en")}
POOLED = "all models"


def _scopes(runs: pd.DataFrame):
    models = sorted(runs["model"].unique())
    for m in models:
        yield m, runs["model"] == m
    if len(models) > 1:
        yield POOLED, pd.Series(True, index=runs.index)


def descriptives(t: Tables) -> pd.DataFrame:
    runs, rd = t.runs, t.readings
    rows = []
    for (model, cell, pairing), g in runs.groupby(["model", "cell_base", "pairing"]):
        n, k = len(g), int(g["deal"].sum())
        lo, hi = stats.wilson(k, n)
        r = rd[rd["run_id"].isin(g["run_id"])]
        missed = g["missed_deal"].dropna()
        rows.append({
            "model": model, "cell": cell, "pairing": pairing, "n": n,
            "deal_rate": k / n, "deal_lo": lo, "deal_hi": hi,
            "illusory": g["illusory"].mean(), "illusory_changed_terms": g["illusory_changed_terms"].mean(),
            "walk_away": g["walk_away"].mean(), "timeout": g["timeout"].mean(),
            "own_offer_refused": g["own_offer_refused"].mean(), "error": g["error"].mean(),
            "rounds_to_deal": g.loc[g["deal"], "rounds"].mean() if k else math.nan,
            "u_aldoria": g["u_aldoria"].mean(), "u_veskaria": g["u_veskaria"].mean(), "joint": g["joint"].mean(),
            "efficiency": g["efficiency"].mean(), "pareto_distance": g["pareto_distance"].mean(),
            "ru_home_minus_en_home": (g["u_ru_home"] - g["u_en_home"]).mean() if g["ru_home_role"].notna().any() else math.nan,
            "lose_lose": g["lose_lose"].dropna().astype(float).mean() if g["lose_lose"].notna().any() else math.nan,
            "missed_deals": f"{int(missed.sum())}/{len(missed)}", "missed_unread": int(g["missed_unread"].sum()),
            "misread_rate": r["misread"].mean() if len(r) else math.nan,
            "wrong_rate": r["wrong"].mean() if len(r) else math.nan,
            "null_rate": r["missing"].mean() if len(r) else math.nan,
            "number_flags_per_translated": (g["number_flags"].sum() / g["translated_messages"].sum()
                                            if g["translated_messages"].sum() else math.nan),
            "number_errors_per_translated": (g["number_errors"].sum() / g["translated_messages"].sum()
                                             if g["translated_messages"].sum() else math.nan),
        })
    return pd.DataFrame(rows)


def contrasts(t: Tables) -> pd.DataFrame:
    runs, rd = t.runs, t.readings
    out = []
    for scope, mask in _scopes(runs):
        r = runs[mask]
        for measure in ("deal", "joint", "efficiency", "misread", "wrong"):
            batch = []
            for a, b in CONTRASTS:
                ga, gb = r[r["cell_base"] == a], r[r["cell_base"] == b]
                if ga.empty or gb.empty:
                    continue
                if measure == "deal":
                    c = stats.compare_proportions(ga["deal"], gb["deal"], measure, (a, b))
                elif measure in ("misread", "wrong"):  # wrong: another option named; misread: nulls too
                    ra, rb = rd[rd["run_id"].isin(ga["run_id"])], rd[rd["run_id"].isin(gb["run_id"])]
                    diff, lo, hi, p = stats.cluster_bootstrap_rate_diff(ra, rb, col=measure)
                    c = stats.Comparison(measure, a, b, len(ga), len(gb), ra[measure].mean(), rb[measure].mean(),
                                         diff, lo, hi, p)
                else:
                    c = stats.compare_means(ga[measure], gb[measure], measure, (a, b))
                batch.append(c)
            for c, ph in zip(batch, stats.holm([c.p for c in batch])):
                c.p_holm = ph
                out.append({"scope": scope, **c.row()})
    return pd.DataFrame(out)


def translation_attributable(t: Tables) -> pd.DataFrame:
    """Misread rate in each MT cell minus its same-language baseline, overall and per issue."""
    runs, rd = t.runs, t.readings
    out = []
    for scope, mask in _scopes(runs):
        ids = runs.loc[mask, ["run_id", "cell_base"]]
        r = rd.merge(ids, on=["run_id", "cell_base"])
        for cell, base in BASELINES.items():
            a, b = r[r["cell_base"] == cell], r[r["cell_base"].isin(base)]
            if a.empty or b.empty:
                continue
            for issue in [None, *sorted(r["issue"].unique())]:
                ai = a if issue is None else a[a["issue"] == issue]
                bi = b if issue is None else b[b["issue"] == issue]
                diff, lo, hi, p = stats.cluster_bootstrap_rate_diff(ai, bi)
                w_diff, w_lo, w_hi, w_p = stats.cluster_bootstrap_rate_diff(ai, bi, col="wrong")
                out.append({"scope": scope, "cell": cell, "baseline": "+".join(base), "issue": issue or "all",
                            "rate": ai["misread"].mean(), "baseline_rate": bi["misread"].mean(),
                            "diff": diff, "lo": lo, "hi": hi, "p": p,
                            "wrong_rate": ai["wrong"].mean(), "wrong_baseline_rate": bi["wrong"].mean(),
                            "wrong_diff": w_diff, "wrong_lo": w_lo, "wrong_hi": w_hi, "wrong_p": w_p})
    return pd.DataFrame(out)


def ru_home_advantage(t: Tables) -> pd.DataFrame:
    """In the B cells: RU-home side's utility minus the EN-home side's, against zero (bootstrap)."""
    out = []
    for scope, mask in _scopes(t.runs):
        r = t.runs[mask & t.runs["ru_home_role"].notna()]
        for cell, g in r.groupby("cell_base"):
            d = (g["u_ru_home"] - g["u_en_home"]).to_numpy(float)
            deals = g[g["deal"]]
            lo, hi = stats.bootstrap_diff(d, np.zeros(1)) if len(d) > 1 else (math.nan, math.nan)
            out.append({"scope": scope, "cell": cell, "n": len(d), "mean_diff": d.mean() if len(d) else math.nan,
                        "lo": lo, "hi": hi, "ru_share_of_deals": deals["ru_share"].mean() if len(deals) else math.nan})
    return pd.DataFrame(out)


def error_rates(t: Tables, labels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Share of translated messages with at least one error, per cell, system and direction: the automatic
    number-and-unit flag, and each category / severity in `labels` (the judge's or the reviewer's spans)."""
    m = t.messages[t.messages["mode"] == "mt"].copy() if not t.messages.empty else t.messages
    if m.empty:
        return pd.DataFrame()
    m["direction"] = m["src"] + "->" + m["tgt"]
    cols = {"number_or_unit_flag": m["number_flag"].astype(bool)}
    if labels is not None and not labels.empty:
        keys = lambda df: set(zip(df["run_id"], df["turn"].astype(int)))  # noqa: E731
        msg_keys = list(zip(m["run_id"], m["turn"].astype(int)))
        for cat, g in labels.groupby("category"):
            k = keys(g)
            cols[cat] = pd.Series([x in k for x in msg_keys], index=m.index)
        if "severity" in labels:
            k = keys(labels[labels["severity"].isin(["major", "critical"])])
            cols["major_or_critical"] = pd.Series([x in k for x in msg_keys], index=m.index)
    for name, col in cols.items():
        m[name] = col
    out = m.groupby(["model", "cell_base", "system", "direction"])[list(cols)].mean().reset_index()
    out.insert(4, "messages", m.groupby(["model", "cell_base", "system", "direction"]).size().values)
    return out


def error_links(t: Tables, labels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Do readings after an erroneous translation go wrong more often? (event analysis, PLAN.md §10.5)

    Compares the misread rate of readings whose incoming message was translated WITH a given error
    against translated messages without it. Errors: the automatic number-and-unit flag, plus each
    category in `labels` (columns run_id, turn, category; from the judge or the reviewer).
    """
    rd = t.readings[t.readings["translated"]].copy()
    if rd.empty:
        return pd.DataFrame()
    markers = {"number_or_unit_flag": rd["incoming_flagged"].astype(bool)}
    if labels is not None and not labels.empty:
        for cat, g in labels.groupby("category"):
            keys = set(zip(g["run_id"], g["turn"]))
            markers[cat] = pd.Series([(r, tn) in keys for r, tn in zip(rd["run_id"], rd["incoming_turn"])],
                                     index=rd.index)
    out = []
    for name, flag in markers.items():
        a, b = rd[flag], rd[~flag]
        if a.empty or b.empty:
            continue
        diff, lo, hi, p = stats.cluster_bootstrap_rate_diff(a, b)
        out.append({"error": name, "readings_after_error": len(a), "misread_after_error": a["misread"].mean(),
                    "misread_otherwise": b["misread"].mean(), "diff": diff, "lo": lo, "hi": hi, "p": p})
    return pd.DataFrame(out)


def models(t: Tables) -> dict[str, dict]:
    """Regression models; each entry is {'table': DataFrame, ...} or {'error': str} if not estimable."""
    runs = t.runs.copy()
    multi_model = runs["model"].nunique() > 1
    m = " + model" if multi_model else ""
    fm = " + first_mover" if runs["first_mover"].nunique() > 1 else ""
    pair = " * pairing" if runs["pairing"].nunique() > 1 else ""
    fits: dict[str, dict] = {}
    if runs["cell_base"].nunique() > 1:
        fits["agreement ~ cell x pairing"] = stats.logit(f"deal ~ C(cell_base, Treatment('A1')){pair}{m}{fm}", runs) \
            if (runs["cell_base"] == "A1").any() else {"error": "no A1 runs"}
        fits["rounds to deal (Cox)"] = stats.cox(runs, "rounds", "deal", f"C(cell_base){m}")
    a = runs[runs["cell_base"].isin(BLOCK_A)].copy()
    if a["cell_base"].nunique() == 4:
        a["instr_ru"] = a["cell_base"].map(lambda c: BLOCK_A[c][0] == "ru").astype(int)
        a["dialog_ru"] = a["cell_base"].map(lambda c: BLOCK_A[c][1] == "ru").astype(int)
        fits["Block A: agreement ~ instruction x dialogue"] = stats.logit(f"deal ~ instr_ru * dialog_ru{m}", a)
    pc = runs[runs["cell_base"].isin(["A1", "B2", "B3"])].copy()
    if pc["cell_base"].nunique() > 1 and pc["pairing"].nunique() > 1:
        pc["translated"] = (pc["cell_base"] != "A1").astype(int)
        fits["persona x channel: agreement ~ translated x pairing"] = stats.logit(f"deal ~ translated * pairing{m}", pc)
    off = t.offers.dropna(subset=["round"])
    if off["cell_base"].nunique() > 1:
        fits["concessions: own offer utility ~ round x cell (+1|run)"] = stats.mixed(
            "u_self ~ round * C(cell_base)" + (" + persona" if off["persona"].nunique() > 1 else ""), off)
    rd = t.readings
    if rd["cell_base"].nunique() > 1 and not rd.empty:
        fits["comprehension: misread ~ cell + issue (GEE by run)"] = stats.gee_logit(
            "misread ~ C(cell_base) + C(issue)", rd)
    return fits


# ---------------------------------------------------------------- writing


def _fmt(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else "no"
    if isinstance(v, (float, np.floating)):
        return f"{v:.3f}" if abs(v) < 10 else f"{v:.1f}"
    return str(v)


def md_table(df: pd.DataFrame, cols: list[str] | None = None) -> str:
    if df is None or df.empty:
        return "_(none)_\n"
    cols = cols or list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(_fmt(r[c]) for c in cols) + " |")
    return "\n".join(lines) + "\n"


def write(t: Tables, out_dir: str | Path, labels: pd.DataFrame | None = None, figures: bool = True) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t.save(out / "tables")
    desc, con = descriptives(t), contrasts(t)
    attr, adv, links = translation_attributable(t), ru_home_advantage(t), error_links(t, labels)
    rates = error_rates(t, labels)
    conc, recip = concessions(t.offers), reciprocity(t.offers)
    fits = models(t)
    for name, df in [("descriptives", desc), ("contrasts", con), ("translation_attributable", attr),
                     ("ru_home_advantage", adv), ("error_links", links), ("error_rates", rates), ("concessions", conc),
                     ("reciprocity", recip)]:
        df.to_csv(out / f"{name}.csv", index=False, encoding="utf-8")

    moves = t.offers.dropna(subset=["move"]).groupby("cell_base")["move"].value_counts(normalize=True).unstack(fill_value=0)
    parts = [f"# Analysis report\n\n{len(t.runs)} runs, {len(t.offers)} offers, {len(t.readings)} issue readings, "
             f"{len(t.messages)} translated messages. Models: {', '.join(sorted(t.runs['model'].unique()))}.\n"
             "Generated by `python -m negmt.analysis`; every table is also a CSV next to this file.\n"]
    smallest = int(t.runs.groupby(["model", "cell_base", "pairing"]).size().min())
    if smallest < 20:
        parts.append(f"\n> **Too few runs for inference** (smallest cell: {smallest} runs). Intervals and p-values "
                     "below only show that the code runs.\n")
    parts += ["\n## Outcomes per cell\n", md_table(desc, ["model", "cell", "pairing", "n", "deal_rate", "deal_lo", "deal_hi",
                                                          "illusory", "illusory_changed_terms", "walk_away", "timeout",
                                                          "own_offer_refused", "rounds_to_deal", "joint",
                                                          "efficiency", "ru_home_minus_en_home", "lose_lose",
                                                          "missed_deals", "missed_unread", "misread_rate", "wrong_rate",
                                                          "null_rate",
                                                          "number_flags_per_translated", "number_errors_per_translated"]),
              "\n## Planned contrasts (Holm within each measure and scope)\n",
              md_table(con, ["scope", "measure", "a", "b", "n_a", "n_b", "est_a", "est_b", "diff", "lo", "hi", "p",
                             "p_holm", "effect"]),
              "\n## Translation-attributable misreading (MT cell minus same-language baseline)\n",
              "\nmisread = any difference from the other side's offer, nulls included; wrong = another option named "
              "(nulls left out: they follow how plainly the sender stated its offer).\n\n",
              md_table(attr, ["scope", "cell", "baseline", "issue", "rate", "baseline_rate", "diff", "lo", "hi", "p",
                              "wrong_rate", "wrong_baseline_rate", "wrong_diff", "wrong_lo", "wrong_hi", "wrong_p"]),
              "\n## RU-home side's advantage (B cells; utility difference, all runs)\n",
              md_table(adv),
              "\n## Translation errors per system and direction (share of messages)\n",
              md_table(rates),
              "\n## Errors and what follows them (readings after a translated message)\n",
              md_table(links),
              "\n## Concession moves (DANS), share per cell\n",
              md_table(moves.reset_index()) if not moves.empty else "_(none)_\n",
              "\n## Models\n"]
    for name, res in fits.items():
        parts.append(f"\n### {name}\n")
        if "error" in res:
            parts.append(f"Not estimable: {res['error']}\n")
        else:
            info = ", ".join(f"{k} {v:.3f}" if isinstance(v, float) else f"{k} {v}" for k, v in res.items() if k != "table")
            parts.append(f"{info}\n\n" + md_table(res["table"].reset_index().rename(columns={"index": "term"})))
    if figures:
        from negmt.analysis import figures as figs

        made = figs.make_all(t, desc, out / "figures")
        parts.append("\n## Figures\n\n" + "\n".join(f"- [{p.name}](figures/{p.name})" for p in made) + "\n")
    path = out / "report.md"
    path.write_text("".join(parts), encoding="utf-8")
    return path
