"""Scenario tests: must reproduce the calibration numbers from planning/scenario_check.py."""

from pathlib import Path

import pytest

from negmt.scenario import Scenario

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def sc() -> Scenario:
    return Scenario.from_yaml(ROOT / "configs" / "scenario" / "ostra.yaml")


SPLIT = {i: 2 for i in ["filling", "release", "compensation", "electricity", "monitoring", "communique"]}


def test_structure(sc):
    assert sc.id == "ostra-v1"
    assert list(sc.roles) == ["aldoria", "veskaria"]
    assert sc.issue_ids == ["filling", "release", "compensation", "electricity", "monitoring", "communique"]
    assert all(i.n_options == 5 for i in sc.issues)


def test_every_label_has_both_languages(sc):
    for issue in sc.issues:
        assert issue.label["en"] and issue.label["ru"]
        for opt in issue.options:
            assert opt["en"] and opt["ru"]


def test_outcome_space_size(sc):
    assert sum(1 for _ in sc.all_deals()) == 15_625


def test_split_everything_deal(sc):
    assert sc.utilities(SPLIT) == {"aldoria": 55, "veskaria": 50}


def test_each_side_can_reach_100(sc):
    for role in sc.roles:
        best = {i.id: max(range(5), key=lambda k: i.points[role][k]) for i in sc.issues}
        assert sc.utility(role, best) == 100


def test_pareto_frontier(sc):
    frontier = sc.pareto_frontier()
    assert len(frontier) == 32
    assert len({(d.utility["aldoria"], d.utility["veskaria"]) for d in frontier}) == 31
    assert max(d.utility["aldoria"] + d.utility["veskaria"] for d in frontier) == 140


def test_nash_point(sc):
    nash = sc.nash_point()
    assert nash.utility == {"aldoria": 68, "veskaria": 72}
    assert sc.describe(nash.deal) == {
        "filling": "3 years",
        "release": "45 billion cubic metres per year",
        "compensation": "no fund",
        "electricity": "40% of the dam's output",
        "monitoring": "joint technical commission",
        "communique": "takes note of the positions of both parties",
    }


@pytest.mark.parametrize(
    "batnas, share",
    [({"aldoria": 40, "veskaria": 40}, 0.510), ({"aldoria": 45, "veskaria": 45}, 0.327), ({"aldoria": 50, "veskaria": 50}, 0.167)],
)
def test_zopa_share(sc, batnas, share):
    assert len(sc.zopa(batnas)) / 15_625 == pytest.approx(share, abs=0.001)


def test_monitoring_is_a_shared_interest(sc):
    mon = next(i for i in sc.issues if i.id == "monitoring")
    fav = {r: max(range(5), key=lambda k: mon.points[r][k]) for r in sc.roles}
    assert fav["aldoria"] == fav["veskaria"] == 3


def test_pareto_distance(sc):
    assert sc.pareto_distance(sc.nash_point().deal) == 0
    assert sc.pareto_distance(SPLIT) > 0


@pytest.mark.parametrize(
    "bad",
    [
        {**SPLIT, "filling": 5},  # option out of range
        {k: v for k, v in SPLIT.items() if k != "release"},  # missing issue
        {**SPLIT, "tariffs": 0},  # unknown issue
        {**SPLIT, "filling": True},  # bool is not an option index
    ],
)
def test_invalid_deals_rejected(sc, bad):
    with pytest.raises(ValueError):
        sc.utility("aldoria", bad)


def test_role_names_have_a_russian_genitive(sc):
    assert sc.roles["aldoria"].name_gen["ru"] == "Республики Альдория"
    assert sc.roles["veskaria"].name_gen["ru"] == "Республики Вескария"
    assert sc.roles["aldoria"].name_gen["en"] == sc.roles["aldoria"].name["en"]  # English needs no other form


def test_walk_away_values_can_differ_by_negotiator_model(sc, tmp_path):
    # gate G4 calibrates the baseline agreement rate per negotiator (pilot, 5 Dec)
    per_model = Scenario(sc.id, sc.roles, sc.issues, {"gemma": 50})
    g = per_model.for_models({"aldoria": "gemma", "veskaria": "gemma"})
    assert {r.batna for r in g.roles.values()} == {50.0} and g.batna_by_model == {}  # final: no further overrides
    q = per_model.for_models({"aldoria": "qwen", "veskaria": "qwen"})
    assert {r: x.batna for r, x in q.roles.items()} == {r: x.batna for r, x in sc.roles.items()}
    mixed = per_model.for_models({"aldoria": "gemma", "veskaria": "qwen"})
    assert mixed.roles["aldoria"].batna == 50 and mixed.roles["veskaria"].batna == sc.roles["veskaria"].batna
    assert per_model.roles["aldoria"].batna == sc.roles["aldoria"].batna  # the shared scenario is unchanged
    assert mixed.roles["aldoria"].name == sc.roles["aldoria"].name and mixed.issues == sc.issues
    plain = Scenario(sc.id, sc.roles, sc.issues)
    assert plain.for_models({"aldoria": "gemma", "veskaria": "gemma"}) is plain
    with pytest.raises(ValueError):
        Scenario(sc.id, sc.roles, sc.issues, {"gemma": 150})
    text = (ROOT / "configs" / "scenario" / "ostra.yaml").read_text(encoding="utf-8")
    if "batna_by_model" not in text:
        text += "\nbatna_by_model:\n  gemma: 55\n"
    (tmp_path / "s.yaml").write_text(text, encoding="utf-8")
    loaded = Scenario.from_yaml(tmp_path / "s.yaml")
    assert loaded.batna_by_model and all(0 <= v <= 100 for v in loaded.batna_by_model.values())


def test_a_logged_run_is_valued_with_its_own_walk_away_values(sc):
    # the pilot's logs (45 for everyone) must not be revalued once batna_by_model gives a model another value
    per_model = Scenario(sc.id, sc.roles, sc.issues, {"gemma": 50})
    old = {"agents": {"aldoria": {"model": "gemma"}, "veskaria": {"model": "gemma"}}, "meta": {"git": "x"}}
    assert {r.batna for r in per_model.for_run(old).roles.values()} == {sc.roles["aldoria"].batna}
    new = {**old, "meta": {"git": "y", "batna": {"aldoria": 55, "veskaria": 55}}}
    assert {r.batna for r in per_model.for_run(new).roles.values()} == {55.0}  # what the run recorded
    assert per_model.for_run({"agents": old["agents"]}).roles["veskaria"].batna == sc.roles["veskaria"].batna
