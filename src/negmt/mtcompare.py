"""Pilot gate G8: compare translation systems on real pilot messages, both directions.

    python -m negmt.mtcompare logs/pilot --systems mistral-small-mt nllb-200-600m --out analysis/out/g8
        [--n 200] [--cometkiwi] [--concurrency 8]

Samples N messages that agents wrote in the same-language cells (half English from A1, half
Russian from A2; deterministic), translates each with every system, and reports per system and
direction: number-and-unit errors, CometKiwi (with --cometkiwi), and whether the statement
formulas in configs/mt_probe.yaml stay apart. The verdict follows PLAN.md §14, G8: the first
system (incumbent MT2) stays unless a challenger is at least 0.02 CometKiwi better with no more
number errors (NLLB can be listed for reference; it is MT1 either way). Without CometKiwi the
verdict is left to the reader.

With FINKI's hosted models (since 4 Dec 2026) Mistral Small 3.2 is the only LLM translator available, so G8 is
`--systems mistral-small-mt nllb-200-600m --cometkiwi`: NLLB is MT1 and only a reference, and the verdict says
whether MT2 is the stronger system, as the design (PLAN.md §6) assumes.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import yaml

from negmt import textcheck
from negmt.logio import read_run

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "configs" / "mt_probe.yaml"
MARGIN = 0.02


def sample_messages(log_dir: str | Path, n: int, seed: int = 8) -> pd.DataFrame:
    rows = []
    for path in sorted(Path(log_dir).glob("*.jsonl")):
        spec, turns, _ = read_run(path)
        if spec["cell"] not in ("A1", "A2"):
            continue
        for t in turns:
            if t.output.message.strip():
                rows.append({"run_id": spec["run_id"], "turn": t.turn, "src": t.dialog_lang, "text": t.output.message})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    parts = [g.sample(min(len(g), n // 2), random_state=seed) for _, g in df.groupby("src")]
    return pd.concat(parts).reset_index(drop=True)


def formula_check(translation: str, formula: int | None, tgt: str, stems: dict) -> str:
    """'ok', or what went wrong: the formula's key word is missing, or another formula's word appears."""
    text = translation.lower()
    found = {k for k, words in stems[tgt].items() if any(w in text for w in words)}
    if formula is None:  # contrast sentence: options 0 and 1 must both be recognisable
        return "ok" if {0, 1} <= found else f"merged (found formulas {sorted(found)})"
    if formula not in found:
        return f"formula {formula} not found (found {sorted(found)})"
    wrong = {k for k in found if k != formula and k <= 2}  # 0-2 are the formulas that get merged
    return "ok" if not wrong else f"also reads as formula {sorted(wrong)}"


def compare(messages: pd.DataFrame, translators: dict, probe: dict, concurrency: int = 8,
            qe=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns (per-message results, probe results, summary per system and direction)."""
    jobs = []
    for name in translators:
        for m in messages.to_dict("records"):
            tgt = "ru" if m["src"] == "en" else "en"
            jobs.append(("msg", name, m["src"], tgt, m["text"], m))
        for s in probe["sentences"]:
            for src in ("en", "ru"):
                tgt = "ru" if src == "en" else "en"
                jobs.append(("probe", name, src, tgt, s[src], s))

    def one(job):
        kind, name, src, tgt, text, meta = job
        out = translators[name].translate(text, src, tgt).text
        if kind == "msg":
            missing, extra = textcheck.compare_quantities(text, src, out, tgt)
            # the same definition as the summary's: a unit added to a bare number alone is counted, not an error
            kinds = textcheck.classify_changes(missing, extra)
            return kind, {"run_id": meta["run_id"], "turn": meta["turn"], "system": name, "src": src, "tgt": tgt,
                          "source": text, "translation": out,
                          "number_error": any(kinds[k] for k in textcheck.ERROR_KINDS),
                          "change_kinds": ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())),
                          "numbers_missing": "; ".join(missing), "numbers_extra": "; ".join(extra)}
        return kind, {"id": meta["id"], "system": name, "src": src, "tgt": tgt, "source": text, "translation": out,
                      "check": formula_check(out, meta["formula"], tgt, probe["stems"])}

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, jobs))
    msgs = pd.DataFrame([r for k, r in results if k == "msg"])
    probes = pd.DataFrame([r for k, r in results if k == "probe"])
    if qe is not None and not msgs.empty:
        msgs["cometkiwi"] = qe(msgs["source"].tolist(), msgs["translation"].tolist())
    rows = []
    for (name, src), g in msgs.groupby(["system", "src"]) if not msgs.empty else []:
        p = probes[(probes["system"] == name) & (probes["src"] == src)]
        rows.append({"system": name, "direction": f"{src}->{'ru' if src == 'en' else 'en'}", "messages": len(g),
                     "number_errors": int(g["number_error"].sum()),
                     "cometkiwi": g["cometkiwi"].mean() if "cometkiwi" in g else None,
                     "formulas_kept_apart": f"{int((p['check'] == 'ok').sum())}/{len(p)}"})
    return msgs, probes, pd.DataFrame(rows)


def verdict(summary: pd.DataFrame, incumbent: str, challenger: str) -> str:
    if summary.empty or "cometkiwi" not in summary or summary["cometkiwi"].isna().any():
        return "no CometKiwi scores: decide from the number errors and the formula checks by reading them"
    s = summary.groupby("system").agg(cometkiwi=("cometkiwi", "mean"), number_errors=("number_errors", "sum"))
    gain = s.loc[challenger, "cometkiwi"] - s.loc[incumbent, "cometkiwi"]
    more_errors = s.loc[challenger, "number_errors"] > s.loc[incumbent, "number_errors"]
    if challenger.startswith("nllb"):  # MT1, listed for reference: the design needs MT2 to be the stronger system
        errors = f"number errors {s.loc[incumbent, 'number_errors']} vs {s.loc[challenger, 'number_errors']}"
        stronger = gain < 0 and s.loc[incumbent, "number_errors"] <= s.loc[challenger, "number_errors"]
        return (f"{incumbent} vs MT1 {challenger}: CometKiwi {-gain:+.3f}, {errors}; " +
                ("MT2 is the stronger system, as the design assumes" if stronger else
                 "MT2 is NOT clearly the stronger system: revisit the weaker/stronger framing (PLAN.md §6)"))
    if gain >= MARGIN and not more_errors:
        return f"switch MT2 to {challenger} (CometKiwi +{gain:.3f}, number errors not higher)"
    return f"keep {incumbent} (challenger CometKiwi {gain:+.3f}, number errors {'higher' if more_errors else 'not higher'})"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m negmt.mtcompare", description=__doc__.splitlines()[0])
    p.add_argument("logs")
    p.add_argument("--systems", nargs="+", default=["mistral-small-mt", "nllb-200-600m"],
                   help="incumbent MT2 first, then the challengers")
    p.add_argument("--out", required=True)
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--concurrency", type=int, default=8)  # the FINKI key allows 10 parallel requests
    p.add_argument("--cometkiwi", action="store_true")
    p.add_argument("--models", default=str(ROOT / "configs" / "models.yaml"))
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from negmt.runner import _clients_from_config, load_env_file

    load_env_file(ROOT / ".env")
    msgs = sample_messages(a.logs, a.n)
    if msgs.empty:
        print("no A1/A2 messages in", a.logs)
        return 1
    cfg = yaml.safe_load(Path(a.models).read_text(encoding="utf-8"))
    _, make = _clients_from_config(cfg)
    translators = {name: make(name) for name in a.systems}
    qe = None
    if a.cometkiwi:
        from negmt.qe import cometkiwi as qe
    probe = yaml.safe_load(PROBE.read_text(encoding="utf-8"))
    results, probes, summary = compare(msgs, translators, probe, a.concurrency, qe)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    results.to_csv(out / "messages.csv", index=False, encoding="utf-8")
    probes.to_csv(out / "formulas.csv", index=False, encoding="utf-8")
    summary.to_csv(out / "summary.csv", index=False, encoding="utf-8")
    v = "; ".join(dict.fromkeys(verdict(summary, a.systems[0], c) for c in a.systems[1:])) if len(a.systems) > 1         else "one system only"
    (out / "verdict.json").write_text(json.dumps({"verdict": v, "systems": a.systems}, ensure_ascii=False), encoding="utf-8")
    print(summary.to_string(index=False))
    print("\nformula checks that failed:")
    bad = probes[probes["check"] != "ok"]
    print(bad[["system", "id", "src", "translation", "check"]].to_string(index=False) if not bad.empty else "  none")
    print(f"\nG8: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
