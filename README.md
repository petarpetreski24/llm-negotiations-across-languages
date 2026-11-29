# LLM negotiations across languages

Code and data for the MIPRO 2027 paper *Lost in Translation? Native-Language versus Lingua-Franca Negotiation Between LLM Agents*.

Two retrieval-grounded LLM agents with personas negotiate a fictional multi-issue water treaty (the "Ostra River crisis"). We compare English–English and Russian–Russian negotiations with mixed English–Russian pairs connected by machine translation, vary the instruction and dialogue languages separately, and use back-translation to locate where meaning is lost.

- [PLAN.md](PLAN.md): study design, budget, timeline
- [ARCHITECTURE.md](ARCHITECTURE.md): software design
- [CHECKLIST.md](CHECKLIST.md): progress

## Setup

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use .venv/bin/activate on Linux
pip install -e ".[dev]"
pytest
```

Copy `.env.example` to `.env` and fill in the keys. `.env` is never committed.

On FINKI: `pip install -e ".[finki]"` (runner, NLLB service, BGE-M3, analysis, judge). CometKiwi needs its own environment (`.venv-qe` with `unbabel-comet`), because that package pins older numpy and pandas.

## Running negotiations

Models are named in `configs/models.yaml` and reached over an OpenAI-compatible API, so the same experiment runs on the laptop with free stand-ins, on a hosted API, or on FINKI's GPUs.

```bash
python -m negmt.runner configs/experiments/smoke-local.yaml --check   # ping every model, translator, embedder
python -m negmt.runner configs/experiments/smoke-local.yaml           # laptop stand-ins: infra/local/README.md
python -m negmt.summary logs/smoke-local                              # outcomes, validity, misreads, number/unit errors
```

## Analysis

```bash
pip install -e ".[analysis]"
python -m negmt.analysis logs/main --out analysis/out/main               # tables, contrasts, models, figures, report.md
python -m negmt.backtranslate analysis/out/main/tables/messages.csv --out analysis/out/main/backtranslation.csv
python -m negmt.mtcompare logs/pilot --systems hy-mt2-7b translategemma-27b --out analysis/out/g8   # pilot gate G8
```

On FINKI: `sbatch infra/slurm/serve_models.sbatch configs/experiments/smoke-finki.yaml` (setup steps in ARCHITECTURE.md §6).

## Paper

LaTeX source for Overleaf in [paper/](paper/README.md), on the official MIPRO template. `python paper/check_paper.py` checks citations, references and the template's rules; `python paper/make_tables.py` regenerates the scenario and conditions tables from the configs.

## Russian materials

The Russian prompts, personas, briefs and briefing documents mirror the English ones and are checked automatically; a native speaker reviews them through a spreadsheet ([docs/russian-review/](docs/russian-review/README.md)).

```bash
pip install -e ".[review]"
python -m negmt.review check     # numbers, template code, glossary, leftover English, structure
python -m negmt.review export    # docs/russian-review/review-sheet.xlsx
python -m negmt.review apply returned.xlsx
```

## Layout

```
configs/    scenario, cells, personas, prompts, briefing corpora, models, experiments
src/negmt/  negotiation engine (scenario, agents, protocol, channel, runner)
analysis/   generated reports (analysis/out/, not committed); the code is in src/negmt/analysis/
infra/      FINKI deployment (SLURM job scripts, download manifests, NLLB service, laptop stack)
planning/   calibration and cost scripts
tests/      unit and end-to-end tests
paper/      LaTeX source
```
