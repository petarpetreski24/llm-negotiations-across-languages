import json
from pathlib import Path

import pytest

from negmt.cache import CachedLLM, ResponseCache
from negmt.llm.fake import FakeNegotiator, ScriptedLLM
from negmt.logio import is_complete, log_path
from negmt.prompts import PlainPromptBuilder
from negmt.runner import Experiment, main, pending, plan_runs, run_experiment
from negmt.translation.fake import TaggingTranslator
from tests.conftest import ROOT


def exp(tmp_path, **kw):
    base = dict(id="t", model="fake", reps=2, mt_systems={"MT1": "m1", "MT2": "m2"}, concurrency=8,
                log_dir=str(tmp_path / "logs"), cache_dir=None)
    base.update(kw)
    return Experiment(**base)


def factories(scenario, crash_on=None):
    def llm_factory(model, role, spec):
        if crash_on and crash_on in spec.run_id:
            raise ConnectionError("server down")
        return FakeNegotiator(scenario.issue_ids, spec.agents[role].dialog_lang, scenario.nash_point().deal)

    return llm_factory, lambda name: TaggingTranslator(name)


def test_plan_counts(cells, tmp_path):
    variants, pairings = cells
    assert len(plan_runs(exp(tmp_path, reps=40), variants, pairings)) == 12 * 2 * 40  # full grid: 960
    some = plan_runs(exp(tmp_path, reps=3, cells=["B2", "A1"], persona_pairings=["P2"]), variants, pairings)
    assert len(some) == 3 * 3  # A1, B2, B2-swap
    with pytest.raises(ValueError):
        plan_runs(exp(tmp_path, cells=["Z9"]), variants, pairings)


def test_plan_runs_every_cell_before_the_next_repetition(cells, tmp_path):
    variants, pairings = cells
    specs = plan_runs(exp(tmp_path, reps=3, model=["m1", "m2"]), variants, pairings)
    block = 12 * 2 * 2  # variants x pairings x models
    first = specs[:block]
    assert {s.rep for s in first} == {0} and len({(s.cell, s.persona_pairing, s.agents["aldoria"].model) for s in first}) == block
    assert [s.rep for s in specs[block:2 * block]] == [1] * block


def test_cache_key_covers_the_client_settings(tmp_path):
    class Client(ScriptedLLM):
        def __init__(self, responses, settings):
            super().__init__(responses)
            self.settings = settings

    cache = ResponseCache(tmp_path)
    CachedLLM(Client(['{"x": 1}'], {"top_p": 0.8}), cache).generate("s", [], {}, seed=1)
    assert CachedLLM(Client([], {"top_p": 0.8}), cache).generate("s", [], {}, seed=1).text == '{"x": 1}'
    changed = CachedLLM(Client(['{"x": 2}'], {"top_p": 0.9}), cache)  # same prompt, new sampling: not replayed
    assert changed.generate("s", [], {}, seed=1).text == '{"x": 2}'


def test_parallel_run_and_resume(scenario, cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=2)  # 48 runs
    specs = plan_runs(e, variants, pairings)
    prompts = PlainPromptBuilder()

    first = run_experiment(e, scenario, specs, *factories(scenario), prompts)
    assert first.finished == 48 and first.skipped == 0 and not first.crashed
    assert first.status_counts == {"deal": 48}

    # simulate a crash: lose a few logs, then restart
    lost = specs[:5]
    for s in lost:
        log_path(e.log_dir, s.run_id).unlink()
    again = run_experiment(e, scenario, specs, *factories(scenario), prompts)
    assert again.skipped == 43 and again.finished == 5


def test_infrastructure_failures_are_reported_not_logged(scenario, cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=1, cells=["A1", "A2"], persona_pairings=["P1"])
    specs = plan_runs(e, variants, pairings)
    summary = run_experiment(e, scenario, specs, *factories(scenario, crash_on="/A2/"), PlainPromptBuilder())
    assert summary.finished == 1 and len(summary.crashed) == 1
    assert not log_path(e.log_dir, specs[1].run_id).exists()


def test_cache_serves_repeat_calls(tmp_path):
    inner = ScriptedLLM(['{"x": 1}'])
    cached = CachedLLM(inner, ResponseCache(tmp_path))
    a = cached.generate("s", [{"role": "user", "content": "u"}], {}, seed=1)
    b = cached.generate("s", [{"role": "user", "content": "u"}], {}, seed=1)
    assert a.text == b.text == '{"x": 1}' and b.meta["cached"] and cached.hits == 1 and cached.misses == 1
    with pytest.raises(RuntimeError):  # a different seed is a different request
        cached.generate("s", [{"role": "user", "content": "u"}], {}, seed=2)


@pytest.mark.parametrize("name", sorted(p.name for p in (ROOT / "configs" / "experiments").glob("*.yaml")))
def test_shipped_experiment_configs_dry_run(name, capsys):
    assert main([str(ROOT / "configs" / "experiments" / name), "--dry-run"]) == 0
    assert "runs planned" in capsys.readouterr().out


def test_env_file_loader(tmp_path, monkeypatch):
    from negmt.runner import load_env_file

    monkeypatch.delenv("NEGMT_TEST_A", raising=False)
    monkeypatch.setenv("NEGMT_TEST_B", "kept")
    env = tmp_path / ".env"
    env.write_text("# comment\nNEGMT_TEST_A=http://x:1\nNEGMT_TEST_B=overridden\nEMPTY=\n", encoding="utf-8")
    loaded = load_env_file(env)
    import os
    assert os.environ["NEGMT_TEST_A"] == "http://x:1" and os.environ["NEGMT_TEST_B"] == "kept"
    assert loaded == {"NEGMT_TEST_A": "http://x:1"}


def test_config_builds_every_negotiation_translator(monkeypatch):
    import yaml

    from negmt.runner import _clients_from_config, _setting
    from negmt.translation.identity import IdentityTranslator
    from negmt.translation.nllb import NLLBServiceTranslator
    from negmt.translation.openai_mt import OpenAIMTTranslator

    cfg = yaml.safe_load((ROOT / "configs" / "models.yaml").read_text(encoding="utf-8"))
    monkeypatch.setenv("NLLB_BASE_URL", "http://gpu-node:8003")
    llm_factory, translator_factory = _clients_from_config(cfg)
    assert isinstance(translator_factory("identity"), IdentityTranslator)
    nllb = translator_factory("nllb-200-3.3b")
    assert isinstance(nllb, NLLBServiceTranslator) and nllb.base_url == "http://gpu-node:8003"
    assert isinstance(translator_factory("hy-mt2-7b"), OpenAIMTTranslator)
    assert isinstance(translator_factory("local-small-mt"), OpenAIMTTranslator)
    from negmt.translation.translategemma import TranslateGemmaTranslator

    monkeypatch.delenv("TRANSLATEGEMMA_PATH", raising=False)
    tg = translator_factory("translategemma-27b")  # no tokenizer on disk: the server applies the template
    assert isinstance(tg, TranslateGemmaTranslator) and tg.mode == "parts"
    assert llm_factory("local-small", "aldoria", None) is llm_factory("local-small", "veskaria", None)  # shared

    monkeypatch.delenv("REMOTE_BASE_URL", raising=False)
    with pytest.raises(ValueError):
        llm_factory("remote-dev", "aldoria", None)  # no endpoint configured
    monkeypatch.setenv("REMOTE_BASE_URL", "https://api.example.org/v1")
    monkeypatch.setenv("REMOTE_MODEL", "some/model")
    monkeypatch.setenv("REMOTE_API_KEY", "test-key")
    remote = llm_factory("remote-dev", "aldoria", None)
    assert remote.base_url == "https://api.example.org/v1" and remote.served_name == "some/model"
    assert remote._http.headers["Authorization"] == "Bearer test-key"
    assert _setting({"x": "a", "x_env": "UNSET_VAR_123"}, "x") == "a"


def test_agents_get_briefing_excerpts_in_their_instruction_language(scenario, cells, tmp_path):
    import yaml

    from negmt.logio import read_run
    from negmt.runner import _retrievers_from_config

    variants, pairings = cells
    e = exp(tmp_path, reps=1, cells=["B2"], persona_pairings=["P2"], retrieval={"embedder": "hashing"})
    cfg = yaml.safe_load((ROOT / "configs" / "models.yaml").read_text(encoding="utf-8"))
    factory = _retrievers_from_config(e, cfg, ROOT / "configs")
    specs = plan_runs(e, variants, pairings)
    summary = run_experiment(e, scenario, specs, *factories(scenario), PlainPromptBuilder(), retriever_factory=factory)
    assert summary.finished == 2 and not summary.crashed
    for s in specs:
        _, turns, _ = read_run(log_path(e.log_dir, s.run_id))
        later = [t for t in turns if t.retrieved]
        assert later, s.run_id  # replies after the first have a message to search with
        for t in later:
            assert len(t.retrieved) <= 3 and all(cid.startswith(f"{t.speaker}/") for cid in t.retrieved)
        for role in ("aldoria", "veskaria"):  # no section is shown twice to the same agent
            ids = [cid for t in turns if t.speaker == role for cid in t.retrieved]
            assert len(ids) == len(set(ids))


def test_summary_of_a_log_folder(scenario, cells, tmp_path, capsys):
    from negmt.summary import main as summary_main, summarize

    variants, pairings = cells
    e = exp(tmp_path, reps=1, cells=["A1", "B2"], persona_pairings=["P1"])
    run_experiment(e, scenario, plan_runs(e, variants, pairings), *factories(scenario), PlainPromptBuilder())
    rows, totals = summarize(e.log_dir, scenario)
    assert len(rows) == 3 and {r["status"] for r in rows} == {"deal"}
    assert all(r["read"] > 0 and r["retries"] == 0 for r in rows)
    assert totals["deal_rate"] == 1.0 and totals["first_try_valid_rate"] == 1.0 and totals["right_language_rate"] == 1.0
    assert totals["missed_deals"] == "0/0" and totals["translated_messages"] > 0
    assert summary_main([e.log_dir]) == 0 and "3 runs" in capsys.readouterr().out
    assert summary_main([e.log_dir, "--json"]) == 0 and '"deal_rate": 1.0' in capsys.readouterr().out


def test_pilot_gates_per_negotiator(scenario, cells, tmp_path):
    from types import SimpleNamespace

    from negmt.summary import first_try_valid, report
    from negmt.translation.identity import IdentityTranslator

    variants, pairings = cells
    nash = scenario.nash_point().deal

    def llm_factory(model, role, spec):  # m2 never accepts: its runs time out with a good offer on the table
        return FakeNegotiator(scenario.issue_ids, spec.agents[role].dialog_lang, nash, never_accept=model == "m2")

    common = dict(reps=2, persona_pairings=["P1", "P2"], model=["m1", "m2"], max_rounds=3)
    pilot = exp(tmp_path, id="pilot", cells=["A1"], **common)
    aa = exp(tmp_path, id="aa", cells=["C1"], mt_systems={"MT1": "identity", "MT2": "identity"},
             log_dir=str(tmp_path / "aa"), **common)
    for e in (pilot, aa):
        run_experiment(e, scenario, plan_runs(e, variants, pairings), llm_factory, lambda name: IdentityTranslator(),
                       PlainPromptBuilder())
    res = report(pilot.log_dir, aa.log_dir, scenario)
    g = {m: {x["gate"]: x for x in gs} for m, gs in res["gates"].items()}
    assert g["m1"]["G1 format"]["pass"] and g["m1"]["G2 language"]["pass"]
    assert g["m1"]["G4 calibration"]["pass"] is False  # every A1 run ended in a deal: above 80%
    assert g["m2"]["G4 calibration"]["pass"] is False and g["m2"]["G5 rationality"]["pass"] is False
    assert g["m1"]["G7 A/A"]["pass"] and g["m2"]["G7 A/A"]["pass"] and "all models" in g
    assert res["totals"]["by_model"]["m2"]["outcomes"] == {"timeout": 4}
    assert res["speed"]["tokens_per_run"] > 0 and res["speed"]["gate"]["gate"] == "G9 speed"

    assert first_try_valid(SimpleNamespace(retries=0, retry_codes=[]))
    assert first_try_valid(SimpleNamespace(retries=1, retry_codes=["repeated_message"]))  # a soft check
    assert not first_try_valid(SimpleNamespace(retries=1, retry_codes=["not_json"]))
    assert not first_try_valid(SimpleNamespace(retries=1, retry_codes=[]))  # logs from before retry codes


def test_aa_gate_tests_the_difference_not_overlapping_intervals():
    from negmt.summary import newcombe, wilson

    # pilot (5 Dec): Qwen's A/A 11/20 against A1 15/20 failed the first rule (75% is just outside [34%, 74%])
    lo, hi = wilson(11, 20)
    assert not lo <= 15 / 20 <= hi
    lo, hi = newcombe(11, 20, 15, 20)
    assert lo < 0 < hi  # no evidence of a difference (Fisher p = 0.32)
    lo, hi = newcombe(20, 20, 5, 20)
    assert lo > 0


def test_speed_leaves_out_pauses():
    from negmt.summary import speed

    # 41 runs, one finishing every minute, with a 6-hour stop after the 20th (the pilot's dead session)
    times = [60.0 * i for i in range(20)] + [60.0 * 19 + 6 * 3600 + 60.0 * i for i in range(1, 22)]
    rows = [{"tokens_in": 1000, "tokens_out": 100, "finished_at": x} for x in times]
    res = speed(rows)
    assert res["pauses_left_out"] == 1 and res["runs_per_hour_observed"] == 60.0
    assert res["main_hours_observed"] == 32.0 and res["gate"]["pass"]


def test_several_negotiators_share_one_grid(cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=2, cells=["A1"], persona_pairings=["P2"], model=["qwen3.8-27b", "gemma-4-31b"])
    specs = plan_runs(e, variants, pairings)
    assert [s.agents["aldoria"].model for s in specs] == ["qwen3.8-27b", "gemma-4-31b"] * 2
    assert len({s.run_id for s in specs}) == 4  # the model is part of the run id


def test_check_fails_on_an_nllb_service_without_input_cleaning(capsys):
    from negmt.runner import check_endpoints
    from negmt.translation.base import TranslationResult

    class Service:  # what NLLBServiceTranslator looks like to the check
        def __init__(self, health):
            self._health = health

        def translate(self, text, src, tgt):
            return TranslationResult(text="Мы согласны.", system="nllb")

        def health(self):
            return self._health

    exp = Experiment(id="x", model=[], reps=1, mt_systems={"MT1": "nllb"})
    old = {"ok": True, "model": "nllb-600m"}
    assert check_endpoints(exp, {}, None, lambda name: Service(old)) == 1
    assert "restart infra/mt_service.py" in capsys.readouterr().out
    assert check_endpoints(exp, {}, None, lambda name: Service({**old, "preprocess": "stopes"})) == 0


def test_walk_away_values_follow_the_negotiator_model(scenario, cells, tmp_path):
    import json

    from negmt.logio import read_run
    from negmt.scenario import Scenario

    variants, pairings = cells
    per_model = Scenario(scenario.id, scenario.roles, scenario.issues, {"m2": 50})
    # a deal worth 46-49 to Aldoria: above its walk-away value under m1 (45), below it under m2 (50)
    target = next(d for d in scenario.all_deals() if 45 < d.utility["aldoria"] < 50 and d.utility["veskaria"] > 55)

    def llm_factory(model, role, spec):
        return FakeNegotiator(scenario.issue_ids, spec.agents[role].dialog_lang, target.deal)

    e = exp(tmp_path, reps=1, cells=["A1"], persona_pairings=["P1"], model=["m1", "m2"], max_rounds=3)
    run_experiment(e, per_model, plan_runs(e, variants, pairings), llm_factory, lambda name: TaggingTranslator(name),
                   PlainPromptBuilder())
    seen = set()
    for p in sorted(Path(e.log_dir).glob("*.jsonl")):
        meta = json.loads(p.read_text(encoding="utf-8").splitlines()[0])["meta"]
        spec, turns, out = read_run(p)
        model = spec["run_id"].split("/")[1]
        walkaway = 50.0 if model == "m2" else 45.0
        assert meta["batna"] == {"aldoria": walkaway, "veskaria": walkaway}
        assert f"walk-away value is {walkaway} points" in meta["system_prompts"]["aldoria"]
        assert out.status == "deal" and out.below_batna == (["aldoria"] if model == "m2" else [])
        asked_again = [c for t in turns if t.speaker == "aldoria" for c in t.retry_codes]
        assert ("accept_below_walkaway" in asked_again) == (model == "m2")  # the agent's check uses the run's value
        seen.add(model)
    assert seen == {"m1", "m2"}
    from negmt.summary import summarize

    rows, totals = summarize(e.log_dir, per_model)  # each run valued with the walk-away values in its own header
    assert len(rows) == 2 and totals["outcomes"] == {"deal": 2}
    assert totals["retry_reasons"].get("accept_below_walkaway", 0) >= 1


# ---------------------------------------------------------------- resilience for the main grid (audit, 5 Dec)


def test_a_log_cut_short_is_set_aside_and_its_run_redone(scenario, cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=1, cells=["A1"], persona_pairings=["P1", "P2"])
    specs = plan_runs(e, variants, pairings)
    run_experiment(e, scenario, specs, *factories(scenario), PlainPromptBuilder())
    cut = log_path(e.log_dir, specs[0].run_id)
    text = cut.read_text(encoding="utf-8")
    cut.write_text(text[: len(text) // 2], encoding="utf-8")  # what a disk error or power cut can leave
    assert not is_complete(cut) and is_complete(log_path(e.log_dir, specs[1].run_id))
    assert [s.run_id for s in pending(e, specs, set_aside=False)] == [specs[0].run_id] and cut.exists()
    again = run_experiment(e, scenario, specs, *factories(scenario), PlainPromptBuilder())
    assert again.finished == 1 and again.skipped == 1 and is_complete(cut) and not pending(e, specs)
    assert len(list(cut.parent.glob(cut.name + ".bad-*"))) == 1  # kept for a look; *.jsonl readers skip it


@pytest.mark.parametrize("content,whole", [
    (b'{"type": "spec"}\n{"type": "turn"}\n{"type": "outcome"}\n', True), (b"", False), (b"\x00" * 64, False),
    (b'{"type": "spec"}\n', False), (b'\xff\xfe{"type"', False), (b"[1]\n[2]\n", False),
])
def test_is_complete_on_damaged_files(tmp_path, content, whole):
    p = tmp_path / "x.jsonl"
    p.write_bytes(content)
    assert is_complete(p) is whole and not is_complete(tmp_path / "missing.jsonl")


def test_an_outage_stops_the_pass_and_each_crash_is_noted(scenario, cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=5, cells=["A1"], persona_pairings=["P1", "P2"], concurrency=1)  # 10 runs, one at a time
    specs = plan_runs(e, variants, pairings)
    summary = run_experiment(e, scenario, specs, *factories(scenario, crash_on="/A1/"), PlainPromptBuilder(),
                             max_consecutive_crashes=3)
    assert summary.aborted == "3 runs in a row crashed, the last with ConnectionError: server down"
    assert len(summary.crashed) >= 3 and len(summary.crashed) + summary.not_started == 10 and summary.finished == 0
    noted = [json.loads(l) for l in (Path(e.log_dir) / "_crashes.log").read_text(encoding="utf-8").splitlines()]
    assert [n["run_id"] for n in noted] == [r for r, _ in summary.crashed]
    assert {n["error"] for n in noted} == {"ConnectionError: server down"}


def test_a_damaged_cache_entry_counts_as_a_miss(tmp_path):
    cache = ResponseCache(tmp_path)
    CachedLLM(ScriptedLLM(['{"x": 1}']), cache).generate("s", [], {}, seed=1)
    entry = next(tmp_path.rglob("*.json"))
    entry.write_bytes(b"\x00" * 40)  # what a power cut can leave of an entry not yet on disk
    again = CachedLLM(ScriptedLLM(['{"x": 2}']), cache)
    assert again.generate("s", [], {}, seed=1).text == '{"x": 2}' and again.misses == 1
    assert len(list(tmp_path.rglob("*.corrupt"))) == 1
    assert CachedLLM(ScriptedLLM([]), cache).generate("s", [], {}, seed=1).text == '{"x": 2}'  # stored anew
