from pathlib import Path

import pytest

from negmt.cache import CachedLLM, ResponseCache
from negmt.llm.fake import FakeNegotiator, ScriptedLLM
from negmt.logio import log_path
from negmt.prompts import PlainPromptBuilder
from negmt.runner import Experiment, main, plan_runs, run_experiment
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


@pytest.mark.parametrize("name", ["pilot.yaml", "aa-test.yaml"])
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


def test_several_negotiators_share_one_grid(cells, tmp_path):
    variants, pairings = cells
    e = exp(tmp_path, reps=2, cells=["A1"], persona_pairings=["P2"], model=["qwen3.8-27b", "gemma-4-31b"])
    specs = plan_runs(e, variants, pairings)
    assert [s.agents["aldoria"].model for s in specs] == ["qwen3.8-27b", "gemma-4-31b"] * 2
    assert len({s.run_id for s in specs}) == 4  # the model is part of the run id
