import math

import pandas as pd
import pytest

pytest.importorskip("pandas")
pytest.importorskip("statsmodels")

from negmt.analysis import report, stats, tables  # noqa: E402
from negmt.analysis.__main__ import main as analysis_main  # noqa: E402
from negmt.llm.fake import FakeNegotiator  # noqa: E402
from negmt.prompts import PlainPromptBuilder  # noqa: E402
from negmt.runner import plan_runs, run_experiment  # noqa: E402
from negmt.translation.fake import TaggingTranslator  # noqa: E402
from tests.test_runner import exp  # noqa: E402


# ---------------------------------------------------------------- definitions


@pytest.mark.parametrize("d_self,d_other,move", [
    (0, 0, "silent"), (0, 5, "nice"), (3, 2, "fortunate"), (4, -1, "selfish"), (4, 0, "selfish"),
    (-5, 6, "concession"), (-2, -3, "unfortunate"), (-2, 0, "unfortunate"), (0, -4, "unfortunate"),
])
def test_dans_move_types(d_self, d_other, move):
    assert tables.move_type(d_self, d_other) == move


def test_lose_lose_options(scenario):
    ll = tables.lose_lose_options(scenario)
    assert ll["monitoring"] == {0, 1, 2, 4}  # option 3 (joint commission) beats the others for both sides
    assert all(not v for k, v in ll.items() if k != "monitoring")


def test_wilson_and_newcombe():
    lo, hi = stats.wilson(0, 10)
    assert lo == 0 and hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = stats.wilson(20, 40)
    assert lo == pytest.approx(0.3520, abs=1e-3) and hi == pytest.approx(0.6480, abs=1e-3)
    lo, hi = stats.newcombe(30, 40, 20, 40)
    assert lo < 0.25 < hi and lo > 0


def test_holm():
    assert stats.holm([0.01, 0.04, 0.03, math.nan]) == pytest.approx([0.03, 0.06, 0.06, math.nan], nan_ok=True)


def test_kappa():
    assert stats.cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1
    assert stats.cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0


def test_kaplan_meier():
    km = stats.kaplan_meier([1, 2, 2, 3, 4], [True, True, False, True, False])
    assert km["surv"].tolist() == pytest.approx([1, 0.8, 0.6, 0.3, 0.3])
    assert km["t"].iloc[-1] == 4  # carried on to the last censored round


def test_compare_proportions_and_means():
    c = stats.compare_proportions([True] * 30 + [False] * 10, [True] * 10 + [False] * 30, "deal", ("A1", "A2"))
    assert c.diff == pytest.approx(0.5) and c.p < 0.001 and c.lo < 0.5 < c.hi
    m = stats.compare_means([1, 2, 3, 4, 5], [1, 2, 3, 4, 5], "joint")
    assert m.diff == 0 and m.p == pytest.approx(1.0)


def test_unestimable_models_report_instead_of_raising():
    df = pd.DataFrame({"deal": [False] * 6, "cell_base": ["A1", "A2"] * 3})
    assert "error" in stats.logit("deal ~ C(cell_base)", df)


# ---------------------------------------------------------------- end to end with fake negotiations


def mixed_factories(scenario):
    """Even repetitions reach the Nash deal; odd ones end with Aldoria walking out on that offer (a missed deal)."""
    best_for_aldoria = max(scenario.all_deals(), key=lambda d: (d.utility["aldoria"], d.utility["veskaria"])).deal
    nash = scenario.nash_point().deal

    def llm_factory(model, role, spec):
        lang = spec.agents[role].dialog_lang
        if spec.rep % 2:
            if role == "aldoria":
                return FakeNegotiator(scenario.issue_ids, lang, best_for_aldoria, walk_away_at=3, never_accept=True)
            return FakeNegotiator(scenario.issue_ids, lang, nash, never_accept=True)
        return FakeNegotiator(scenario.issue_ids, lang, nash, accept_from_turn=2)

    return llm_factory, lambda name: TaggingTranslator(name)


@pytest.fixture(scope="module")
def logs(tmp_path_factory, scenario, cells):
    tmp = tmp_path_factory.mktemp("analysis")
    variants, pairings = cells
    e = exp(tmp, reps=4, cells=["A1", "A2", "B2", "C1"], persona_pairings=["P1", "P2"])
    run_experiment(e, scenario, plan_runs(e, variants, pairings), *mixed_factories(scenario), PlainPromptBuilder())
    return e.log_dir


def test_tables(logs, scenario):
    t = tables.load(logs, scenario)
    assert len(t.runs) == 5 * 2 * 4  # A1, A2, B2, B2-swap, C1
    deals, walks = t.runs[t.runs["deal"]], t.runs[t.runs["walk_away"]]
    assert len(deals) == len(walks) == 20
    nash = scenario.nash_point()
    assert (deals["u_aldoria"] == nash.utility["aldoria"]).all() and deals["efficiency"].between(0, 1).all()
    assert walks["missed_deal"].all() and deals["missed_deal"].isna().all()  # Nash beats Aldoria's walk-away value
    assert not t.runs["missed_unread"].any()  # the fakes read every issue of the offer they walk away from
    b = t.runs[t.runs["cell_base"] == "B2"]
    assert set(b["ru_home_role"]) == {"aldoria", "veskaria"} and t.runs.loc[t.runs["cell_base"] == "A1", "ru_home_role"].isna().all()
    assert set(t.messages["cell_base"]) == {"B2", "C1"} and len(t.messages) == t.runs["translated_messages"].sum()
    assert not t.readings["misread"].any()  # the tagging translator keeps the offer codes intact
    assert set(t.readings.loc[t.readings["cell_base"] == "B2", "translated"]) == {True}
    conc = tables.concessions(t.offers)
    assert len(conc) == 2 * len(t.runs) and (conc["concession"] == 0).all()  # fakes never move


def test_report_contrasts_and_attribution(logs, scenario):
    t = tables.load(logs, scenario)
    con = report.contrasts(t)
    deal = con[con["measure"] == "deal"]
    assert set(zip(deal["a"], deal["b"])) == {("A1", "A2"), ("C1", "A1")}
    assert deal["p_holm"].notna().all() and (deal["diff"] == 0).all()
    attr = report.translation_attributable(t)
    assert set(attr["cell"]) == {"B2", "C1"} and (attr.loc[attr["issue"] == "all", "diff"] == 0).all()
    desc = report.descriptives(t)
    assert (desc["deal_rate"] == 0.5).all() and len(desc) == 4 * 2


def test_error_links_with_labels(logs, scenario):
    t = tables.load(logs, scenario)
    m = t.messages.iloc[:3]
    labels = pd.DataFrame({"run_id": m["run_id"], "turn": m["turn"], "category": "semantic"})
    links = report.error_links(t, labels)
    assert "semantic" in set(links["error"])
    rates = report.error_rates(t, labels.assign(severity="major"))
    assert set(rates["cell_base"]) == {"B2"}  # round trips (C1) are scored separately
    assert rates["semantic"].sum() > 0 and (rates["major_or_critical"] == rates["semantic"]).all()


def test_cli_writes_report_and_figures(logs, tmp_path):
    out = tmp_path / "out"
    assert analysis_main([logs, "--out", str(out)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "## Planned contrasts" in text and "Too few runs" in text
    for name in ("runs", "offers", "readings", "messages"):
        assert (out / "tables" / f"{name}.csv").exists()
    for fig in ("agreement_by_cell", "time_to_agreement", "concessions", "misreads"):
        assert (out / "figures" / f"{fig}.pdf").exists()


def test_illusory_agreement_from_changed_terms_is_told_apart(scenario, cells, tmp_path):
    """An "acceptance" whose terms differ from the acceptor's own reading of the other side's offer is a counter-offer,
    not a misunderstanding (pilot-fixcheck, 5 Dec); after a misreading the accepted terms equal the reading."""
    import json

    from negmt.llm.fake import ScriptedLLM
    from negmt.orchestrator import run_negotiation
    from negmt.translation.fake import CorruptingTranslator
    from tests.test_orchestrator import fakes, spec_for, translators

    nash = scenario.nash_point().deal
    changed = {**nash, "communique": 0}  # still worth far more than walking away to Veskaria

    def reply(message, offer, decision="continue", accepted=None, understood=None):
        return json.dumps({"message": message, "my_offer": offer, "their_offer_as_understood": understood or {},
                           "decision": decision, "accepted_terms": accepted, "plan": "p"})

    spec = spec_for(cells, "A1")
    llms = {
        "aldoria": ScriptedLLM([reply("We propose a five-year filling period and the other terms listed.", nash),
                                reply("We accept the terms we proposed.", nash, "accept", nash, changed)]),
        "veskaria": ScriptedLLM([reply("We accept your proposal, with one final change to the statement.", changed,
                                       "accept", changed, nash)]),
    }
    run_negotiation(spec, scenario, llms, PlainPromptBuilder(), translators(), log_dir=tmp_path / "changed")
    t = tables.load(tmp_path / "changed", scenario)
    assert t.runs["illusory"].all() and t.runs["illusory_changed_terms"].all()

    spec = spec_for(cells, "B2")
    trans = {"fake-nllb": CorruptingTranslator("fake-nllb"), "fake-tg": TaggingTranslator("fake-tg")}
    run_negotiation(spec, scenario, fakes(scenario, spec), PlainPromptBuilder(), trans, log_dir=tmp_path / "misread")
    t = tables.load(tmp_path / "misread", scenario)
    assert t.runs["illusory"].all() and not t.runs["illusory_changed_terms"].any()


def test_walking_away_from_ones_own_accepted_proposal_is_told_apart(scenario, cells, tmp_path):
    """A side that walks away right after the other side accepted its own latest proposal (pilot-fixcheck, 5 Dec:
    Gemma proposing terms worth less to it than walking away) is counted apart; other walk-aways are not."""
    import json

    from negmt.llm.fake import ScriptedLLM
    from negmt.orchestrator import run_negotiation
    from tests.test_orchestrator import spec_for, translators

    nash = scenario.nash_point().deal
    other = {**nash, "communique": 0}

    def reply(message, offer, decision="continue", accepted=None):
        return json.dumps({"message": message, "my_offer": offer, "their_offer_as_understood": {},
                           "decision": decision, "accepted_terms": accepted, "plan": "p"})

    for name, veskaria, expected in [
        ("own", reply("We accept your proposal as it stands.", nash, "accept", nash), True),
        ("other", reply("We propose a different joint statement instead.", other), False),
    ]:
        llms = {"aldoria": ScriptedLLM([reply("We propose a five-year filling period and the other terms listed.", nash),
                                        reply("We have to walk away from these talks.", nash, "walk_away")]),
                "veskaria": ScriptedLLM([veskaria])}
        run_negotiation(spec_for(cells, "A1"), scenario, llms, PlainPromptBuilder(), translators(),
                        log_dir=tmp_path / name)
        t = tables.load(tmp_path / name, scenario)
        assert t.runs["walk_away"].all() and t.runs["own_offer_refused"].tolist() == [expected]


def test_a_walk_away_from_a_better_offer_read_with_blanks_is_told_apart(scenario, cells, tmp_path):
    """The value check adds up only complete readings, so a walk-away whose reading has blanks gets past it
    (smoke-finki-api8, 5 Dec). Such missed deals are counted apart; the fakes' walk-aways read every issue."""
    import json

    from negmt.llm.fake import ScriptedLLM
    from negmt.orchestrator import run_negotiation
    from tests.test_orchestrator import spec_for, translators

    nash = scenario.nash_point().deal
    best = max(scenario.all_deals(), key=lambda d: (d.utility["aldoria"], d.utility["veskaria"])).deal
    blank = {i: None for i in scenario.issue_ids}

    def reply(message, offer, decision="continue", understood=None):
        return json.dumps({"message": message, "my_offer": offer, "their_offer_as_understood": understood or {},
                           "decision": decision, "accepted_terms": None, "plan": "p"})

    llms = {"aldoria": ScriptedLLM([reply("We propose a three-year filling period and the other terms listed.", best),
                                    reply("We cannot accept this and leave the talks.", best, "walk_away", blank)]),
            "veskaria": ScriptedLLM([reply("We propose a five-year filling period and the other terms listed.", nash)])}
    run_negotiation(spec_for(cells, "A1"), scenario, llms, PlainPromptBuilder(), translators(), log_dir=tmp_path)
    t = tables.load(tmp_path, scenario)
    assert t.runs["missed_deal"].all() and t.runs["missed_unread"].all()
