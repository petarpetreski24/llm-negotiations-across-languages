"""LLM judge for translation errors, offer extraction, the reviewer's sample and agreement (PLAN.md §10).

    python -m negmt.judge label   BT.csv --model gemma4-26b-a4b --out DIR [--ids SAMPLE.csv] [--limit N]
        error spans (semantic / pragmatic / cultural, type, severity, offer relevance) and tone ratings
        for every back-translated message (output of negmt.backtranslate); resumable
    python -m negmt.judge offers  LOG_DIR [LOG_DIR ...] --model gemma4-26b-a4b --out DIR [--limit N]
        the offer each message states in words, from the sender's text and from the delivered translation;
        separates the sender's own inconsistency from what translation changed
    python -m negmt.judge sample  DIR/messages_judged.csv --n 150 --out sheet.xlsx
        stratified sample for the Russian reviewer (judge's labels hidden)
    python -m negmt.judge import  returned.xlsx --out human.csv
    python -m negmt.judge agree   A.csv B.csv
        Cohen's kappa between two message-level label tables (judge vs reviewer, judge vs second judge)

Message-level tables have one row per (run_id, turn) and columns semantic / pragmatic / cultural
holding the most severe label: none, minor, major or critical.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import pandas as pd

from negmt.scenario import Scenario

ROOT = Path(__file__).resolve().parents[2]
GUIDELINES = ROOT / "configs" / "judge" / "guidelines.md"
LANG = {"en": "English", "ru": "Russian"}
TYPES = {
    "semantic": ["number", "unit", "option", "omission", "addition", "negation", "named_entity", "term", "condition"],
    "pragmatic": ["commitment", "stance", "speech_act", "formality", "hedge"],
    "cultural": ["idiom", "diplomatic_formula", "cultural_reference", "register"],
}
CATEGORY_OF = {t: c for c, ts in TYPES.items() for t in ts}
CATEGORIES = list(TYPES)
SEVERITIES = ["none", "minor", "major", "critical"]
TONE = ["assertiveness", "politeness", "commitment"]


# ---------------------------------------------------------------- prompts and schemas


def error_schema() -> dict:
    scale = {"type": "integer", "enum": [1, 2, 3, 4, 5]}
    tone = {"type": "object", "properties": {k: scale for k in TONE}, "required": TONE, "additionalProperties": False}
    error = {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": CATEGORIES},
            "type": {"type": "string", "enum": list(CATEGORY_OF)},
            "severity": {"type": "string", "enum": SEVERITIES[1:]},
            "offer_relevant": {"type": "boolean"},
            "span_source": {"type": "string"},
            "span_translation": {"type": "string"},
            "note": {"type": "string"},
        },
        "required": ["category", "type", "severity", "offer_relevant", "span_source", "span_translation", "note"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"errors": {"type": "array", "items": error},
                       "tone": {"type": "object", "properties": {"source": tone, "translation": tone},
                                "required": ["source", "translation"], "additionalProperties": False}},
        "required": ["errors", "tone"],
        "additionalProperties": False,
    }


def offer_schema(scenario: Scenario) -> dict:
    props = {i.id: {"anyOf": [{"type": "integer", "enum": list(range(i.n_options))}, {"type": "null"}]}
             for i in scenario.issues}
    return {"type": "object", "properties": {"offer": {"type": "object", "properties": props,
                                                       "required": scenario.issue_ids, "additionalProperties": False}},
            "required": ["offer"], "additionalProperties": False}


def conforms(value: Any, schema: dict) -> bool:
    """Does a parsed reply follow one of the judge's schemas? Covers what they use: type, enum, properties,
    required, additionalProperties false, items and anyOf. A model in JSON mode (Gemma behind FINKI's LiteLLM,
    schema_style json_mode) sees the schema only in the prompt, so its replies are checked here."""
    if "anyOf" in schema:
        return any(conforms(value, s) for s in schema["anyOf"])
    if "enum" in schema and value not in schema["enum"]:
        return False
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict) or any(k not in value for k in schema.get("required", [])):
            return False
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and any(k not in props for k in value):
            return False
        return all(conforms(value[k], sub) for k, sub in props.items() if k in value)
    if kind == "array":
        return isinstance(value, list) and all(conforms(v, schema.get("items", {})) for v in value)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return {"string": isinstance(value, str), "boolean": isinstance(value, bool), "null": value is None}.get(kind, True)


def format_note(schema: dict) -> str:
    """The reply format, spelled out: a model without server-side schema enforcement only sees it here."""
    return "Reply with JSON only, in exactly this format (JSON schema):\n" + json.dumps(schema, ensure_ascii=False)


def scenario_context(scenario: Scenario) -> str:
    """The issues and their options, written "option 3: ..." as in the negotiators' own prompt. A list numbered
    "0. ... 3. USD 500 million" was read one off by the Gemma judge: it gave option 2 for a plain "USD 500 million"
    in 2 of 3 repeats, and 10 of the 11 compensation offers it extracted from smoke-finki-api4 that differed from
    the sender's own were exactly one option lower (5 Dec)."""
    lines = []
    for issue in scenario.issues:
        lines.append(f"- {issue.label['en']} / {issue.label['ru']} (key \"{issue.id}\"):")
        for k, opt in enumerate(issue.options):
            lines.append(f"  option {k}: {opt['en']} / {opt['ru']}")
    return "\n".join(lines)


def label_prompt(item: dict, guidelines: str, context: str) -> tuple[str, str]:
    system = (f"{guidelines}\n\n# The issues and options under negotiation (English / Russian)\n{context}\n\n"
              + format_note(error_schema()))
    src, tgt = item["src"], item["tgt"]
    user = (f"Source ({LANG[src]}):\n<<<{item['source_text']}>>>\n\n"
            f"Translation ({LANG[tgt]}):\n<<<{item['delivered_text']}>>>\n")
    back = item.get("back_text")
    if isinstance(back, str) and back.strip():
        user += f"\nBack-translation into {LANG[src]} (machine-made, may contain its own errors):\n<<<{back}>>>\n"
    return system, user


def offer_prompt(text: str, lang: str, context: str, schema: dict) -> tuple[str, str]:
    system = ("You read one message from a negotiation over a river treaty and record the proposal it states. "
              "For each issue, give the number of the option the message proposes or accepts for that issue, or null "
              "if the message does not state one. Do not guess: only options the message actually names or clearly "
              "describes count.\n\n# Issues and options (English / Russian)\n" + context + "\n\n" + format_note(schema))
    return system, f"Message ({LANG[lang]}):\n<<<{text}>>>"


# ---------------------------------------------------------------- calling the judge


def _call_json(client, system: str, user: str, schema: dict, retries: int = 2) -> tuple[Optional[dict], str]:
    """Greedy first; a greedy retry would repeat the same reply, so retries sample (temperature 0.3, new seed).
    A reply counts only if it parses and follows the schema; otherwise (None, the last raw reply)."""
    raw = ""
    for attempt in range(retries + 1):
        resp = client.generate(system, [{"role": "user", "content": user}], schema,
                               temperature=0.0 if attempt == 0 else 0.3, seed=attempt)
        raw = resp.text
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if conforms(parsed, schema):
            return parsed, raw
    return None, raw


def normalize_judgment(j: dict) -> tuple[dict, int]:
    """Make each error's category agree with its type (the type wins). Returns (judgment, fixes)."""
    fixes = 0
    for e in j.get("errors", []):
        cat = CATEGORY_OF.get(e.get("type"))
        if cat and e.get("category") != cat:
            e["category"] = cat
            fixes += 1
    return j, fixes


def resumable_map(items: list[dict], key: Callable[[dict], tuple], fn: Callable[[dict], dict], out_jsonl: Path,
                  concurrency: int = 8, progress=print) -> list[dict]:
    done: dict[tuple, dict] = {}
    if out_jsonl.exists():
        for line in out_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[key(r)] = r
    todo = [it for it in items if key(it) not in done]
    progress(f"{len(items)} items, {len(done)} done before, {len(todo)} to go")
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    with out_jsonl.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(fn, it) for it in todo]
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            with lock:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                done[key(r)] = r
            if i % 100 == 0 or i == len(todo):
                progress(f"  {i}/{len(todo)}")
    wanted = {key(it) for it in items}
    return [r for k, r in done.items() if k in wanted]


def _key(r: dict) -> tuple:
    return (r["run_id"], int(r["turn"]))


def label(items: pd.DataFrame, client, judge_name: str, out_dir: Path, scenario: Scenario,
          concurrency: int = 8, progress=print) -> tuple[pd.DataFrame, pd.DataFrame]:
    guidelines = GUIDELINES.read_text(encoding="utf-8")
    context = scenario_context(scenario)
    schema = error_schema()

    def one(item: dict) -> dict:
        system, user = label_prompt(item, guidelines, context)
        j, raw = _call_json(client, system, user, schema)
        fixes = 0
        if j is not None:
            j, fixes = normalize_judgment(j)
        return {"run_id": item["run_id"], "turn": int(item["turn"]), "judge": judge_name, "judgment": j,
                "category_fixes": fixes, "raw": None if j is not None else raw}

    results = resumable_map(items.to_dict("records"), _key, one, out_dir / f"judgments-{judge_name}.jsonl",
                            concurrency, progress)
    return tables_from_judgments(results, items)


def tables_from_judgments(results: list[dict], items: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(labels: one row per error span, messages: one row per message with the most severe label per category)."""
    meta = items.set_index(["run_id", "turn"])
    labels, msgs = [], []
    for r in results:
        k = (r["run_id"], int(r["turn"]))
        info = meta.loc[k].to_dict() if k in meta.index else {}
        base = {"run_id": r["run_id"], "turn": int(r["turn"]), "judge": r["judge"]}
        j = r.get("judgment")
        row = {**base, **{c: None for c in CATEGORIES}, "n_errors": None, "offer_relevant_errors": None,
               "parse_failed": j is None, "cell_base": info.get("cell_base"), "forward_system": info.get("forward_system"),
               "src": info.get("src"), "tgt": info.get("tgt")}
        if j is not None:
            worst = {c: 0 for c in CATEGORIES}
            for e in j["errors"]:
                labels.append({**base, **{k2: e.get(k2) for k2 in ("category", "type", "severity", "offer_relevant",
                                                                    "span_source", "span_translation", "note")}})
                worst[e["category"]] = max(worst[e["category"]], SEVERITIES.index(e["severity"]))
            row.update({c: SEVERITIES[v] for c, v in worst.items()})
            row["n_errors"] = len(j["errors"])
            row["offer_relevant_errors"] = sum(bool(e.get("offer_relevant")) for e in j["errors"])
            for side in ("source", "translation"):
                for t in TONE:
                    row[f"{t}_{side}"] = j["tone"][side][t]
            for t in TONE:
                row[f"{t}_drift"] = row[f"{t}_translation"] - row[f"{t}_source"]
        msgs.append(row)
    return pd.DataFrame(labels), pd.DataFrame(msgs)


def message_texts(log_dirs: Iterable[str | Path]) -> pd.DataFrame:
    """Every message with the sender's own offer, plus the delivered text when it was translated."""
    from negmt.logio import read_run

    rows = []
    for d in log_dirs:
        for path in sorted(Path(d).glob("*.jsonl")):
            spec, turns, _ = read_run(path)
            for t in turns:
                c = t.channel
                rows.append({"run_id": spec["run_id"], "turn": t.turn, "cell_base": spec["cell"].split("-")[0],
                             "lang": t.dialog_lang, "text": t.output.message, "my_offer": json.dumps(t.output.my_offer),
                             "delivered_text": c.delivered_text if c and c.mode != "none" else None,
                             "delivered_lang": c.tgt if c and c.mode != "none" else None})
    return pd.DataFrame(rows)


def extract_offers(messages: pd.DataFrame, client, judge_name: str, out_dir: Path, scenario: Scenario,
                   concurrency: int = 8, progress=print) -> pd.DataFrame:
    context = scenario_context(scenario)
    schema = offer_schema(scenario)

    def read(text, lang):
        system, user = offer_prompt(text, lang, context, schema)
        j, _ = _call_json(client, system, user, schema)
        return j["offer"] if j else None

    def one(m: dict) -> dict:
        sent = read(m["text"], m["lang"])
        got = read(m["delivered_text"], m["delivered_lang"]) if isinstance(m.get("delivered_text"), str) else None
        return {"run_id": m["run_id"], "turn": int(m["turn"]), "judge": judge_name, "stated": sent, "delivered": got}

    results = resumable_map(messages.to_dict("records"), _key, one, out_dir / f"offers-{judge_name}.jsonl",
                            concurrency, progress)
    meta = messages.set_index(["run_id", "turn"])
    rows = []
    for r in results:
        m = meta.loc[(r["run_id"], r["turn"])]
        own = json.loads(m["my_offer"])
        for issue in scenario.issue_ids:
            stated = (r["stated"] or {}).get(issue)
            delivered = (r["delivered"] or {}).get(issue) if r["delivered"] is not None else None
            rows.append({"run_id": r["run_id"], "turn": r["turn"], "cell_base": m["cell_base"], "issue": issue,
                         "my_offer": own[issue], "stated": stated,
                         "stated_matches_offer": None if stated is None else stated == own[issue],
                         "delivered": delivered, "translated": isinstance(m["delivered_text"], str),
                         "translation_changed": (None if stated is None or not isinstance(m["delivered_text"], str)
                                                 else delivered != stated)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- reviewer sample, import, agreement


SHEET_COLUMNS = ["ID", "Direction", "Source", "Translation", "Back-translation (machine)",
                 "Semantic", "Pragmatic", "Cultural", "Comment"]


def stratified_sample(judged: pd.DataFrame, n: int, seed: int = 150) -> pd.DataFrame:
    """Proportional over forward system x direction x (judge found an error), at least 3 per non-empty stratum."""
    j = judged[~judged["parse_failed"].astype(bool)].copy()
    j["flagged"] = j[CATEGORIES].ne("none").any(axis=1)
    groups = j.groupby(["forward_system", "src", "flagged"], dropna=False)
    sizes = groups.size()
    alloc = (sizes / sizes.sum() * n).round().astype(int).clip(lower=3).clip(upper=sizes)
    while alloc.sum() > n:  # rounding and the minimum of 3 can overshoot ...
        alloc[alloc.idxmax()] -= 1
    while alloc.sum() < min(n, int(sizes.sum())):  # ... or undershoot: top up the strata with room left
        room = sizes - alloc
        alloc[room.idxmax()] += 1
    parts = [g.sample(int(alloc[k]), random_state=seed) for k, g in groups if alloc[k] > 0]
    return pd.concat(parts).sample(frac=1, random_state=seed).reset_index(drop=True)


def export_sheet(sample: pd.DataFrame, texts: pd.DataFrame, path: str | Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation

    t = texts.set_index(["run_id", "turn"])
    wb = Workbook()
    ws = wb.active
    ws.title = "Labels"
    ws.append(SHEET_COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, r in enumerate(sample.itertuples(), 1):
        x = t.loc[(r.run_id, int(r.turn))]
        ws.append([f"{r.run_id}#{int(r.turn)}", f"{x['src']} -> {x['tgt']}", x["source_text"], x["delivered_text"],
                   x.get("back_text") or "", "", "", "", ""])
    dv = DataValidation(type="list", formula1='"none,minor,major,critical"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"F2:H{len(sample) + 1}")
    for col, width in zip("ABCDEFGHI", (28, 10, 60, 60, 50, 11, 11, 11, 30)):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def import_sheet(path: str | Path) -> pd.DataFrame:
    from openpyxl import load_workbook

    ws = load_workbook(path, read_only=True)["Labels"]
    rows = list(ws.iter_rows(values_only=True))
    head = list(rows[0])
    out = []
    for r in rows[1:]:
        d = dict(zip(head, r))
        if not d.get("ID"):
            continue
        run_id, _, turn = str(d["ID"]).rpartition("#")
        labels = {c.lower(): (str(d[c]).strip().lower() if d[c] else None) for c in ("Semantic", "Pragmatic", "Cultural")}
        bad = [v for v in labels.values() if v and v not in SEVERITIES]
        if bad:
            raise ValueError(f"{d['ID']}: unknown labels {bad}")
        out.append({"run_id": run_id, "turn": int(turn), **labels, "comment": d.get("Comment")})
    return pd.DataFrame(out)


def agreement(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Kappa per category on presence (any severity) and on severity, plus 'any error'; rows both labelled."""
    from negmt.analysis.stats import cohen_kappa

    m = a.merge(b, on=["run_id", "turn"], suffixes=("_a", "_b"))
    m = m.dropna(subset=[f"{c}_{s}" for c in CATEGORIES for s in "ab"])
    rows = []
    if m.empty:
        return pd.DataFrame(rows)
    for c in CATEGORIES:
        xa, xb = m[f"{c}_a"].tolist(), m[f"{c}_b"].tolist()
        pa, pb = [x != "none" for x in xa], [x != "none" for x in xb]
        rows.append({"label": c, "n": len(m), "presence_kappa": cohen_kappa(pa, pb),
                     "presence_agreement": sum(x == y for x, y in zip(pa, pb)) / len(m),
                     "severity_kappa": cohen_kappa(xa, xb), "rate_a": sum(pa) / len(m), "rate_b": sum(pb) / len(m)})
    anya = m[[f"{c}_a" for c in CATEGORIES]].ne("none").any(axis=1).tolist()
    anyb = m[[f"{c}_b" for c in CATEGORIES]].ne("none").any(axis=1).tolist()
    rows.append({"label": "any error", "n": len(m), "presence_kappa": cohen_kappa(anya, anyb),
                 "presence_agreement": sum(x == y for x, y in zip(anya, anyb)) / len(m), "severity_kappa": None,
                 "rate_a": sum(anya) / len(m), "rate_b": sum(anyb) / len(m)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- command line


def _client(model: str, models_path: str, max_tokens: int = 2048):
    import yaml

    from negmt.runner import load_env_file, openai_client

    load_env_file(ROOT / ".env")
    cfg = yaml.safe_load(Path(models_path).read_text(encoding="utf-8"))
    client = openai_client(model, cfg["models"][model])
    client.max_tokens = max(client.max_tokens, max_tokens)  # several error spans need more room than a negotiation reply
    return client


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m negmt.judge", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    models_default = str(ROOT / "configs" / "models.yaml")
    q = sub.add_parser("label")
    q.add_argument("bt")
    q.add_argument("--model", default="gemma4-26b-a4b")
    q.add_argument("--out", required=True)
    q.add_argument("--ids", help="CSV with run_id, turn: judge only these messages (e.g. the reviewer's sample)")
    q.add_argument("--limit", type=int)
    q.add_argument("--concurrency", type=int, default=8)  # FINKI key: 10 parallel
    q.add_argument("--models", default=models_default)
    q = sub.add_parser("offers")
    q.add_argument("logs", nargs="+")
    q.add_argument("--model", default="gemma4-26b-a4b")
    q.add_argument("--out", required=True)
    q.add_argument("--limit", type=int)
    q.add_argument("--concurrency", type=int, default=8)  # FINKI key: 10 parallel
    q.add_argument("--models", default=models_default)
    q = sub.add_parser("sample")
    q.add_argument("judged")
    q.add_argument("--bt", required=True, help="the back-translation CSV the judge read (for the texts)")
    q.add_argument("--n", type=int, default=150)
    q.add_argument("--out", required=True)
    q = sub.add_parser("import")
    q.add_argument("sheet")
    q.add_argument("--out", required=True)
    q = sub.add_parser("agree")
    q.add_argument("a")
    q.add_argument("b")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    scenario = Scenario.from_yaml(ROOT / "configs" / "scenario" / "ostra.yaml")

    if a.cmd == "label":
        items = pd.read_csv(a.bt)
        if a.ids:
            ids = pd.read_csv(a.ids)[["run_id", "turn"]]
            items = items.merge(ids, on=["run_id", "turn"])
        if a.limit:
            items = items.head(a.limit)
        out = Path(a.out)
        labels, msgs = label(items, _client(a.model, a.models), a.model, out, scenario, a.concurrency)
        labels.to_csv(out / f"labels-{a.model}.csv", index=False, encoding="utf-8")
        msgs.to_csv(out / f"messages_judged-{a.model}.csv", index=False, encoding="utf-8")
        failed = int(msgs["parse_failed"].sum()) if not msgs.empty else 0
        print(f"{len(msgs)} messages judged ({failed} unparseable), {len(labels)} error spans -> {out}")
    elif a.cmd == "offers":
        msgs = message_texts(a.logs)
        if a.limit:
            msgs = msgs.head(a.limit)
        out = Path(a.out)
        res = extract_offers(msgs, _client(a.model, a.models), a.model, out, scenario, a.concurrency)
        res.to_csv(out / f"offers_extracted-{a.model}.csv", index=False, encoding="utf-8")
        stated = res.dropna(subset=["stated_matches_offer"])
        changed = res.dropna(subset=["translation_changed"])
        print(f"{len(res)} issue readings -> {out}")
        if len(stated):
            print(f"  messages state the sender's own offer on {stated['stated_matches_offer'].astype(bool).mean():.0%}"
                  f" of the issues they mention")
        if len(changed):
            print(f"  translation changed {changed['translation_changed'].astype(bool).mean():.0%} of those in translated messages")
    elif a.cmd == "sample":
        judged = pd.read_csv(a.judged)
        sample = stratified_sample(judged, a.n)
        path = export_sheet(sample, pd.read_csv(a.bt), a.out)
        sample[["run_id", "turn"]].to_csv(Path(a.out).with_suffix(".ids.csv"), index=False)
        print(f"{len(sample)} messages -> {path}")
    elif a.cmd == "import":
        df = import_sheet(a.sheet)
        df.to_csv(a.out, index=False, encoding="utf-8")
        print(f"{len(df)} labelled messages -> {a.out}")
    elif a.cmd == "agree":
        print(agreement(pd.read_csv(a.a), pd.read_csv(a.b)).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
