"""The paper stays consistent with the code: generated tables are current, and the LaTeX checks pass."""

import importlib.util

import yaml

from negmt.scenario import Scenario
from tests.conftest import ROOT

PAPER = ROOT / "paper"


def load(name):
    spec = importlib.util.spec_from_file_location(name, PAPER / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_generated_tables_match_the_configs():
    mt = load("make_tables")
    scenario = Scenario.from_yaml(ROOT / "configs" / "scenario" / "ostra.yaml")
    cells = yaml.safe_load((ROOT / "configs" / "cells.yaml").read_text(encoding="utf-8"))
    assert (PAPER / "tables" / "issues.tex").read_text(encoding="utf-8") == mt.issues_table(scenario), \
        "run python paper/make_tables.py"
    assert (PAPER / "tables" / "conditions.tex").read_text(encoding="utf-8") == mt.conditions_table(cells), \
        "run python paper/make_tables.py"


def test_paper_checks_pass(capsys):
    assert load("check_paper").main() == 0, capsys.readouterr().out


def test_template_files_are_the_official_ones():
    # MIPRO.cls from the official MIPRO LaTeX template (mipro.hr author instructions), unchanged
    cls = (PAPER / "MIPRO.cls").read_text(encoding="utf-8")
    assert r"\LoadClass[a4paper,conference,10pt]{IEEEtran}" in cls
    assert "left=0.72in, right=0.72in, top=1in, bottom=1in, columnsep=0.25in" in cls
    main = (PAPER / "main.tex").read_text(encoding="utf-8")
    assert r"\documentclass{MIPRO}" in main and r"\bibliographystyle{IEEEtran}" in main
    assert r"\pagestyle" not in main  # MIPRO: no page numbers (the conference class prints none)
