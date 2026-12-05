"""Paper figures (PDF for LaTeX, PNG for a quick look), sized for one column of a two-column page.

Colour follows the entity: each cell keeps the same colour in every figure (fixed categorical
order), and every series also has its own marker or line style so the figures survive grey-scale
printing. Magnitudes (misread rates) use one sequential blue ramp.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from negmt.analysis import stats  # noqa: E402
from negmt.analysis.tables import Tables  # noqa: E402

# reference categorical palette, fixed order (dataviz skill, light mode)
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
CELL_ORDER = ["A1", "A2", "A3", "A4", "B1", "B2", "B3", "C1", "C2"]
CELL_COLOR = {c: SERIES[i % len(SERIES)] for i, c in enumerate(["A1", "A2", "B1", "B2", "B3", "C1", "C2", "A3"])}
CELL_COLOR["A4"] = "#52514e"  # ninth entity: neutral ink rather than a generated hue
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*", "h"]
CELL_MARKER = {c: MARKERS[i] for i, c in enumerate(CELL_ORDER)}
BLUES = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
COL_W = 3.4  # inches


def _style():
    plt.rcParams.update({
        "font.size": 7, "axes.titlesize": 7, "axes.labelsize": 7, "xtick.labelsize": 6.5, "ytick.labelsize": 6.5,
        "legend.fontsize": 6.5, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
        "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
        "grid.color": GRID, "grid.linewidth": 0.5, "axes.axisbelow": True, "lines.linewidth": 1.4,
        "pdf.fonttype": 42, "savefig.bbox": "tight", "savefig.dpi": 300,
    })


def _save(fig, out: Path, name: str) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / f"{name}.pdf", out / f"{name}.png"]
    for p in paths:
        fig.savefig(p)
    plt.close(fig)
    return paths


def _rounds_axis(ax):
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))


def _legend_below(ax):
    ax.legend(frameon=False, ncol=9, loc="upper center", bbox_to_anchor=(0.5, -0.22), handlelength=1.6,
              columnspacing=1.0)


def _cells(present) -> list[str]:
    return [c for c in CELL_ORDER if c in set(present)]


def agreement(desc: pd.DataFrame, out: Path) -> list[Path]:
    """Agreement rate per cell with Wilson 95% intervals; one panel per model, one series per pairing."""
    models = sorted(desc["model"].unique())
    fig, axes = plt.subplots(1, len(models), figsize=(COL_W * (1 if len(models) == 1 else 2), 1.9),
                             sharey=True, squeeze=False)
    pairings = sorted(desc["pairing"].unique())
    for ax, model in zip(axes[0], models):
        d = desc[desc["model"] == model]
        cells = _cells(d["cell"])
        x = np.arange(len(cells))
        for j, pairing in enumerate(pairings):
            dp = d[d["pairing"] == pairing].set_index("cell").reindex(cells)
            off = (j - (len(pairings) - 1) / 2) * 0.22
            ax.errorbar(x + off, dp["deal_rate"], yerr=[(dp["deal_rate"] - dp["deal_lo"]).clip(lower=0), (dp["deal_hi"] - dp["deal_rate"]).clip(lower=0)],
                        fmt=MARKERS[j], ms=4, color=SERIES[j], ecolor=SERIES[j], elinewidth=1, capsize=0,
                        label={"P1": "Dove–Dove", "P2": "Hawk–Dove"}.get(pairing, pairing))
        ax.set_xticks(x, cells)
        ax.set_ylim(-0.03, 1.03)
        ax.set_title(model, color=INK)
    axes[0][0].set_ylabel("Agreement rate (95% CI)")
    handles, names = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, names, frameon=False, ncol=len(names), loc="upper center", bbox_to_anchor=(0.5, 0.0))
    return _save(fig, out, "agreement_by_cell")


def time_to_agreement(t: Tables, out: Path) -> list[Path]:
    """Kaplan-Meier: share of negotiations without agreement by round, per cell (pooled over models)."""
    runs = t.runs
    fig, ax = plt.subplots(figsize=(COL_W, 2.0))
    styles = ["-", "--", "-.", ":"]
    for i, cell in enumerate(_cells(runs["cell_base"])):
        g = runs[runs["cell_base"] == cell]
        km = stats.kaplan_meier(g["rounds"], g["deal"])
        ax.step(km["t"], km["surv"], where="post", color=CELL_COLOR[cell], ls=styles[i % 4], label=cell)
    ax.set_xlabel("Round")
    ax.set_ylabel("No agreement yet")
    ax.set_ylim(0, 1.02)
    _rounds_axis(ax)
    _legend_below(ax)
    return _save(fig, out, "time_to_agreement")


def concession_curves(t: Tables, out: Path) -> list[Path]:
    """Mean utility of each side's own offer by round, per cell (pooled over sides and models)."""
    off = t.offers
    fig, ax = plt.subplots(figsize=(COL_W, 2.0))
    for cell in _cells(off["cell_base"]):
        m = off[off["cell_base"] == cell].groupby("round")["u_self"].mean()
        ax.plot(m.index, m.values, color=CELL_COLOR[cell], marker=CELL_MARKER[cell], ms=3.5, label=cell)
    ax.set_xlabel("Round")
    ax.set_ylabel("Own offer's utility")
    _rounds_axis(ax)
    _legend_below(ax)
    return _save(fig, out, "concessions")


def misread_heatmap(t: Tables, out: Path) -> list[Path]:
    """Misread rate per issue and cell (all readings, pooled over models), values printed in each cell."""
    rd = t.readings
    if rd.empty:
        return []
    cells = _cells(rd["cell_base"])
    issues = list(dict.fromkeys(rd["issue"]))
    m = rd.pivot_table(index="issue", columns="cell_base", values="misread", aggfunc="mean").reindex(index=issues, columns=cells)
    fig, ax = plt.subplots(figsize=(COL_W, 0.3 * len(issues) + 0.6))
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("blues", BLUES)
    vmax = max(0.05, float(np.nanmax(m.values)))
    ax.imshow(m.values, cmap=cmap, vmin=0, vmax=vmax, aspect="auto")
    for i in range(len(issues)):
        for j in range(len(cells)):
            v = m.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:.0%}", ha="center", va="center", fontsize=6,
                        color="white" if v > 0.55 * vmax else INK)
    ax.set_xticks(range(len(cells)), cells)
    ax.set_yticks(range(len(issues)), issues)
    ax.grid(False)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Misread offers per issue", color=INK)
    return _save(fig, out, "misreads")


def make_all(t: Tables, desc: pd.DataFrame, out_dir: str | Path) -> list[Path]:
    _style()
    out = Path(out_dir)
    made: list[Path] = []
    if not t.runs.empty:
        made += agreement(desc, out) + time_to_agreement(t, out)
    if not t.offers.empty:
        made += concession_curves(t, out)
    made += misread_heatmap(t, out)
    return [p for p in made if p.suffix == ".pdf"]
