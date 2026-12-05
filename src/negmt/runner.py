"""Experiment runner: expands the grid, runs negotiations concurrently, resumes after crashes.

    python -m negmt.runner configs/experiments/pilot.yaml --dry-run   # list the runs
    python -m negmt.runner configs/experiments/pilot.yaml --check     # ping every model and translator
    python -m negmt.runner configs/experiments/pilot.yaml

Models, translators and embedders are looked up by name in configs/models.yaml, so the same
experiment runs against laptop stand-ins, a hosted API or the FINKI servers by changing names or URLs.

A run whose log file exists is skipped, so killing and restarting the runner is safe.
Logs are written atomically (see logio.write_run), so a crashed run leaves no log and is redone.
A log that is there but cut short (a disk error) is moved aside and its run redone.
Crashed runs are listed in <log_dir>/_crashes.log. For long runs use negmt.supervise, which restarts this runner
until every run is logged.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import yaml

from negmt.cache import CachedLLM, ResponseCache
from negmt.cells import CellVariant, build_run_spec, load_cells
from negmt.logio import is_complete, log_path
from negmt.orchestrator import run_negotiation
from negmt.prompts import PromptBuilder, TemplatePromptBuilder
from negmt.scenario import Scenario
from negmt.schemas import RunSpec

ROOT = Path(__file__).resolve().parents[2]

LLMFactory = Callable[[str, str, RunSpec], Any]  # (model name, role, spec) -> LLM client
TranslatorFactory = Callable[[str], Any]  # system name -> translator
RetrieverFactory = Callable[[RunSpec], Mapping[str, Any]]  # spec -> {role: retriever}


@dataclass
class Experiment:
    id: str
    model: str | list[str]  # one negotiator, or several that each play the full grid
    reps: int
    cells: list[str] | str = "all"
    persona_pairings: list[str] = field(default_factory=lambda: ["P1", "P2"])
    max_rounds: int = 10
    temperature: Optional[float] = 0.7
    mt_systems: dict[str, str] = field(default_factory=dict)
    concurrency: int = 32
    log_dir: str = "logs"
    cache_dir: Optional[str] = "cache"
    retrieval: Optional[dict[str, Any]] = None  # {embedder: <name in models.yaml>}; None = no briefing excerpts

    @property
    def models(self) -> list[str]:
        return [self.model] if isinstance(self.model, str) else list(self.model)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "Experiment":
        return cls(**yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def plan_runs(exp: Experiment, variants: list[CellVariant], pairings: Mapping[str, Mapping[str, str]]) -> list[RunSpec]:
    wanted = None if exp.cells == "all" else set(exp.cells)
    chosen = [v for v in variants if wanted is None or v.base in wanted or v.name in wanted]
    if wanted is not None:
        unknown = wanted - {v.base for v in variants} - {v.name for v in variants}
        if unknown:
            raise ValueError(f"unknown cells: {sorted(unknown)}")
    # Repetition first, then cell, pairing and model: a run stopped half-way leaves a balanced sample of every
    # cell, and the cells that use the laptop's NLLB service (B2, C1) are spread over the whole run instead of
    # queueing on it together. Run ids and seeds do not depend on the order.
    specs = []
    for rep in range(exp.reps):
        for v in chosen:
            for p in exp.persona_pairings:
                for model in exp.models:  # interleaved, so both negotiators stay busy
                    specs.append(build_run_spec(
                        experiment=exp.id, variant=v, pairing_name=p, pairing=pairings[p], rep=rep, model=model,
                        mt_systems=exp.mt_systems, max_rounds=exp.max_rounds, temperature=exp.temperature,
                    ))
    return specs


@dataclass
class RunSummary:
    planned: int = 0
    skipped: int = 0
    finished: int = 0
    crashed: list[tuple[str, str]] = field(default_factory=list)
    status_counts: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0
    last: str = ""  # the run that just finished, with its status
    aborted: str = ""  # why the pass stopped early (max_consecutive_crashes), if it did
    not_started: int = 0  # runs left for the next pass after stopping early


def pending(exp: Experiment, specs: list[RunSpec], set_aside: bool = True) -> list[RunSpec]:
    """The runs without a complete log. A log that is there but cut short or unreadable is renamed to
    <name>.bad-<time> (kept for a look, never read as a run), so its run is redone."""
    todo = []
    for s in specs:
        path = log_path(exp.log_dir, s.run_id)
        if path.exists():
            if is_complete(path):
                continue
            if set_aside:
                try:
                    path.replace(path.with_name(f"{path.name}.bad-{time.strftime('%Y%m%d-%H%M%S')}"))
                except OSError:  # held open elsewhere: the run's new log replaces it anyway
                    pass
        todo.append(s)
    return todo


def note_crash(log_dir: str | Path, run_id: str, err: BaseException) -> None:
    """One JSON line per crashed run in <log_dir>/_crashes.log (not *.jsonl, so nothing reads it as a run log)."""
    try:
        path = Path(log_dir) / "_crashes.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "run_id": run_id,
                                "error": f"{type(err).__name__}: {err}"[:2000]}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def run_experiment(
    exp: Experiment,
    scenario: Scenario,
    specs: list[RunSpec],
    llm_factory: LLMFactory,
    translator_factory: TranslatorFactory,
    prompts: PromptBuilder,
    progress: Optional[Callable[[RunSummary], None]] = None,
    retriever_factory: Optional[RetrieverFactory] = None,
    max_consecutive_crashes: Optional[int] = None,
) -> RunSummary:
    """Runs every spec without a complete log. With max_consecutive_crashes, a pass in which that many runs crash
    in a row (a server or the network down: nothing else would succeed either) stops starting new runs; the ones
    already going finish, and the rest are left for the next pass."""
    summary = RunSummary(planned=len(specs))
    todo = pending(exp, specs)
    summary.skipped = len(specs) - len(todo)
    cache = ResponseCache(exp.cache_dir) if exp.cache_dir else None
    systems = {s.channel.system for s in todo if s.channel.system}
    translators = {name: translator_factory(name) for name in systems}

    def one(spec: RunSpec):
        llms = {}
        for role in scenario.roles:
            client = llm_factory(spec.agents[role].model, role, spec)
            llms[role] = CachedLLM(client, cache) if cache else client
        retrievers = retriever_factory(spec) if retriever_factory else None
        # each role's walk-away value can depend on the model playing it (scenario batna_by_model, gate G4)
        run_scenario = scenario.for_models({r: spec.agents[r].model for r in scenario.roles})
        return run_negotiation(spec, run_scenario, llms, prompts, translators, retrievers, log_dir=exp.log_dir)

    t0 = time.perf_counter()
    streak = 0  # runs crashed in a row
    with ThreadPoolExecutor(max_workers=max(1, exp.concurrency)) as pool:
        futures = {pool.submit(one, s): s for s in todo}
        for fut in as_completed(futures):
            if fut.cancelled():  # not started before the pass stopped early
                continue
            spec = futures[fut]
            try:
                res = fut.result()
                streak = 0
                summary.finished += 1
                summary.status_counts[res.outcome.status] = summary.status_counts.get(res.outcome.status, 0) + 1
                summary.last = f"{spec.run_id} {res.outcome.status}"
            except Exception as err:  # infrastructure failure: no log written, rerun later
                streak += 1
                summary.crashed.append((spec.run_id, f"{type(err).__name__}: {err}"))
                summary.last = f"{spec.run_id} CRASHED {type(err).__name__}"
                note_crash(exp.log_dir, spec.run_id, err)
                if max_consecutive_crashes and streak >= max_consecutive_crashes and not summary.aborted:
                    summary.aborted = f"{streak} runs in a row crashed, the last with {type(err).__name__}: {err}"
                    summary.not_started = sum(f.cancel() for f in futures)  # True for each run not yet started
            summary.seconds = time.perf_counter() - t0
            if progress:
                progress(summary)
    summary.seconds = time.perf_counter() - t0
    return summary


# ---------------- command line ----------------

def _setting(cfg: Mapping[str, Any], key: str, default: Any = None) -> Any:
    """cfg[key], unless cfg[key + "_env"] names an environment variable that is set."""
    env = cfg.get(f"{key}_env")
    return (os.environ.get(env) if env else None) or cfg.get(key, default)


def openai_client(name: str, cfg: Mapping[str, Any]):
    """An OpenAI-compatible client for a models.yaml entry: vLLM, llama.cpp, Ollama or a hosted API."""
    from negmt.llm.openai_compat import OpenAICompatClient

    base_url, served = _setting(cfg, "base_url"), _setting(cfg, "served_name")
    if not base_url or not served:
        raise ValueError(f"{name}: needs base_url and served_name (directly or through *_env variables)")
    return OpenAICompatClient(
        base_url=base_url, served_name=served, model=name, api_key=_setting(cfg, "api_key", "EMPTY"),
        sampling=cfg.get("sampling"), extra_body=cfg.get("extra_body"), max_tokens=cfg.get("max_tokens", 1024),
        schema_style=cfg.get("schema_style", "json_schema"), timeout=cfg.get("timeout", 180.0),
    )


def translategemma_translator(name: str, cfg: Mapping[str, Any]):
    """TranslateGemma: prompt rendered with the checkpoint's own template if its tokenizer is on disk, else 'parts'."""
    from negmt.translation.translategemma import TranslateGemmaTranslator, tokenizer_renderer

    tokenizer = _setting(cfg, "tokenizer")
    mode = cfg.get("mode") or ("rendered" if tokenizer else "parts")
    renderer = tokenizer_renderer(tokenizer) if mode == "rendered" else None
    return TranslateGemmaTranslator(openai_client(name, cfg), name=name, mode=mode, renderer=renderer)


def _clients_from_config(models_cfg: Mapping[str, Any]) -> tuple[LLMFactory, TranslatorFactory]:
    from negmt.translation.identity import IdentityTranslator
    from negmt.translation.nllb import NLLBServiceTranslator
    from negmt.translation.openai_mt import OpenAIMTTranslator

    shared: dict[str, Any] = {}
    lock = threading.Lock()

    def llm_factory(model: str, role: str, spec: RunSpec):
        with lock:
            if model not in shared:
                cfg = models_cfg["models"][model]
                if cfg["kind"] != "openai_compat":
                    raise ValueError(f"model {model}: unsupported kind {cfg['kind']}")
                shared[model] = openai_client(model, cfg)
            return shared[model]

    def translator_factory(name: str):
        cfg = models_cfg["translators"][name]
        kind = cfg["kind"]
        if kind == "identity":
            return IdentityTranslator()
        if kind == "nllb_service":
            return NLLBServiceTranslator(_setting(cfg, "base_url"), name=name)
        if kind == "openai_mt":
            return OpenAIMTTranslator(openai_client(name, cfg), name=name, temperature=cfg.get("temperature"),
                                      prompt_style=cfg.get("prompt_style", "hy-mt2"))
        if kind == "translategemma":
            return translategemma_translator(name, cfg)
        raise NotImplementedError(f"translator {name}: unknown kind {kind}")

    return llm_factory, translator_factory


def _retrievers_from_config(exp: Experiment, models_cfg: Mapping[str, Any], root: Path) -> Optional[RetrieverFactory]:
    if not exp.retrieval:
        return None
    from negmt.rag import RetrieverPool, make_embedder

    name = exp.retrieval["embedder"]
    pool = RetrieverPool(root / "corpora", make_embedder(models_cfg["embedders"][name]), exp.cache_dir)

    def factory(spec: RunSpec):  # each agent searches its own briefing book, in its instruction language
        return {role: pool.get(role, a.instr_lang) for role, a in spec.agents.items()}

    return factory


def serving_info(exp: Experiment, models_cfg: Mapping[str, Any], llm_factory: LLMFactory,
                 translator_factory: TranslatorFactory) -> dict[str, Any]:
    """Which checkpoint actually answers behind each name, as the servers report it."""
    info: dict[str, Any] = {"experiment": exp.id, "time": time.strftime("%Y-%m-%d %H:%M:%S")}

    def ask(name: str, fn):
        try:
            info[name] = fn()
        except Exception as err:
            info[name] = f"unavailable: {type(err).__name__}"

    for model in exp.models:
        ask(f"model {model}", lambda model=model: [{k: m.get(k) for k in ("id", "root", "max_model_len")}
                                                   for m in llm_factory(model, "check", None).models()])
    for system in sorted(set(exp.mt_systems.values())):
        t = translator_factory(system)
        if hasattr(t, "health"):
            ask(f"translator {system}", t.health)
        elif hasattr(t, "client"):
            ask(f"translator {system}", lambda t=t: [{k: m.get(k) for k in ("id", "root")} for m in t.client.models()])
    if exp.retrieval:
        info["embedder"] = models_cfg["embedders"][exp.retrieval["embedder"]]
    return info


def check_endpoints(exp: Experiment, models_cfg: Mapping[str, Any], llm_factory: LLMFactory,
                    translator_factory: TranslatorFactory) -> int:
    """Smoke-test every service an experiment needs before starting it. Returns 1 if any fails."""
    from negmt.rag import make_embedder

    checks: list[tuple[str, Callable[[], str]]] = [
        (f"model {model}", lambda model=model: llm_factory(model, "check", None).chat(
            [{"role": "user", "content": "Reply with the single word OK."}], max_tokens=8)[0])
        for model in exp.models
    ]
    def translator_check(system: str) -> str:
        t = translator_factory(system)
        text = t.translate("We agree.", "en", "ru").text
        if hasattr(t, "health") and "preprocess" not in t.health():
            # infra/mt_service.py before 5 Dec: without NLLB's input cleaning it drops «quoted» phrases
            raise RuntimeError("the NLLB service runs code without input cleaning: restart infra/mt_service.py")
        return text

    for slot, system in sorted(exp.mt_systems.items()):
        checks.append((f"translator {slot}={system}", lambda system=system: translator_check(system)))
    if exp.retrieval:
        name = exp.retrieval["embedder"]
        checks.append((f"embedder {name}", lambda: f"{len(make_embedder(models_cfg['embedders'][name]).embed(['test'])[0])} dims"))
    checks.append(("checkpoints", lambda: serving_info(exp, models_cfg, llm_factory, translator_factory)))
    failed = 0
    for label, fn in checks:
        t0 = time.perf_counter()
        try:
            out = fn()
            print(f"  ok    {label}: {out!r} ({time.perf_counter() - t0:.1f}s)")
        except Exception as err:
            failed += 1
            print(f"  FAIL  {label}: {type(err).__name__}: {err}")
    return 1 if failed else 0


def load_env_file(path: str | Path) -> dict[str, str]:
    """Read KEY=VALUE lines from a .env file into os.environ (existing variables win). Returns what was set."""
    p = Path(path)
    loaded: dict[str, str] = {}
    if not p.exists():
        return loaded
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
    return loaded


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment")
    ap.add_argument("--config-root", default=str(ROOT / "configs"))
    ap.add_argument("--dry-run", action="store_true", help="only list the planned runs")
    ap.add_argument("--check", action="store_true",
                    help="send one small request to every model, translator and embedder the experiment uses")
    ap.add_argument("--max-consecutive-crashes", type=int, default=0, metavar="N",
                    help="stop starting runs once N in a row have crashed (an outage); 0 = never (default)")
    args = ap.parse_args(argv)

    root = Path(args.config_root)
    exp = Experiment.from_yaml(args.experiment)
    scenario = Scenario.from_yaml(root / "scenario" / "ostra.yaml")
    variants, pairings = load_cells(root / "cells.yaml")
    specs = plan_runs(exp, variants, pairings)
    done = len(specs) - len(pending(exp, specs, set_aside=False))
    print(f"{exp.id}: {len(specs)} runs planned, {done} already logged, models {', '.join(exp.models)}", flush=True)
    if args.dry_run:
        for s in specs[:20]:
            print("  ", s.run_id, s.channel.mode, s.channel.system or "")
        if len(specs) > 20:
            print(f"   … {len(specs) - 20} more")
        return 0

    load_env_file(ROOT / ".env")  # service URLs (and an HF token for downloads), never committed
    models_cfg = yaml.safe_load((root / "models.yaml").read_text(encoding="utf-8"))
    llm_factory, translator_factory = _clients_from_config(models_cfg)
    if args.check:
        return check_endpoints(exp, models_cfg, llm_factory, translator_factory)
    retriever_factory = _retrievers_from_config(exp, models_cfg, root)
    Path(exp.log_dir).mkdir(parents=True, exist_ok=True)  # record what served this run, next to its logs
    (Path(exp.log_dir) / f"_serving-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(
        json.dumps(serving_info(exp, models_cfg, llm_factory, translator_factory), indent=1), encoding="utf-8")

    def progress(s: RunSummary):  # one line per finished run, so a SLURM log shows where the job is
        n, total = s.finished + len(s.crashed), s.planned - s.skipped
        eta = s.seconds / n * (total - n) if n else 0
        print(f"  [{n}/{total}] {s.last} | elapsed {s.seconds / 60:.0f} min, about {eta / 60:.0f} min left"
              f" | crashed {len(s.crashed)} | {s.status_counts}", flush=True)

    summary = run_experiment(exp, scenario, specs, llm_factory, translator_factory,
                             TemplatePromptBuilder(root), progress, retriever_factory,
                             max_consecutive_crashes=args.max_consecutive_crashes or None)
    print(f"finished {summary.finished}, skipped {summary.skipped}, crashed {len(summary.crashed)} "
          f"in {summary.seconds:.0f}s; outcomes {summary.status_counts}")
    for run_id, err in summary.crashed[:10]:
        print("  crashed:", run_id, err)
    if summary.aborted:
        print(f"=== stopped early: {summary.aborted}; {summary.not_started} runs left for the next pass", flush=True)
        return 2
    return 1 if summary.crashed else 0


if __name__ == "__main__":
    raise SystemExit(main())
