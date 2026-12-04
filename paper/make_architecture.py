"""Draw Fig. 1 (framework architecture) for the paper: paper/figures/architecture.pdf (+ .png preview).

    python paper/make_architecture.py

Drawn at its printed size: one column wide (8.35 cm in the MIPRO template), so the font sizes below
are the printed sizes (6.4-7.4 pt). Vector PDF with TrueType fonts (Type 42).
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parent / "figures"
INK, MUTED = "#0b0b0b", "#52514e"
AGENT_FILL, AGENT_EDGE = "#e3eefc", "#2a78d6"     # blue tint / categorical slot 1
CHANNEL_FILL, CHANNEL_EDGE = "#fde8de", "#eb6834"  # orange tint / categorical slot 2
LOG_FILL, LOG_EDGE = "#f0efec", "#8a8985"
W, H = 3.29, 2.55  # inches
AW, CX, CW = 0.31, 0.375, 0.25  # agent width; channel x and width (axes fractions)
FS_TITLE, FS, FS_SMALL = 7.4, 6.6, 6.4


def box(ax, x, y, w, h, fill, edge, lw=0.9, style="round,pad=0.01,rounding_size=0.025"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=style, fc=fill, ec=edge, lw=lw))


def arrow(ax, a, b, color=INK, lw=0.9, ls="-"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=7, color=color, lw=lw, ls=ls,
                                 shrinkA=0, shrinkB=0))


def text(ax, x, y, s, size=FS, bold=False, color=INK):
    ax.text(x, y, s, ha="center", va="center", fontsize=size, color=color, weight="bold" if bold else "normal")


def agent(ax, x, name, home):
    box(ax, x, 0.29, AW, 0.69, AGENT_FILL, AGENT_EDGE)
    cx = x + AW / 2
    text(ax, cx, 0.935, name, FS_TITLE, bold=True)
    text(ax, cx, 0.885, home, FS_SMALL, color=MUTED)
    for i, r in enumerate(["Persona", "Brief + scores", "Briefing book"]):
        yy = 0.81 - i * 0.075
        box(ax, x + 0.02, yy - 0.03, AW - 0.04, 0.06, "white", "#9ec5f4", lw=0.5,
            style="round,pad=0.004,rounding_size=0.012")
        text(ax, cx, yy, r)
    for i, r in enumerate(["LLM reply:", "message, offer,", "understood offer,", "decision, plan"]):
        text(ax, cx, 0.575 - i * 0.065, r, bold=(i == 0))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    left, right = 0.01, 1 - 0.01 - AW
    agent(ax, left, "Agent A", "English home")
    agent(ax, right, "Agent B", "Russian home")

    box(ax, CX, 0.46, CW, 0.42, CHANNEL_FILL, CHANNEL_EDGE)
    text(ax, CX + CW / 2, 0.835, "Translation", FS_TITLE, bold=True)
    text(ax, CX + CW / 2, 0.785, "channel", FS_TITLE, bold=True)
    for i, r in enumerate(["none", "MT1: NLLB", "MT2: Mistral", "round trip"]):
        text(ax, CX + CW / 2, 0.72 - i * 0.065, r)

    a_edge, b_edge = left + AW, right  # only the message field crosses, in both directions
    arrow(ax, (a_edge, 0.665), (CX, 0.665))
    arrow(ax, (CX + CW, 0.665), (b_edge, 0.665))
    arrow(ax, (b_edge, 0.53), (CX + CW, 0.53))
    arrow(ax, (CX, 0.53), (a_edge, 0.53))

    box(ax, 0.01, 0.025, 0.98, 0.19, LOG_FILL, LOG_EDGE)
    text(ax, 0.5, 0.165, "Log and score every turn", FS_TITLE, bold=True)
    text(ax, 0.5, 0.11, "offers, decisions, translations, number check", FS_SMALL)
    text(ax, 0.5, 0.06, "outcomes, concessions, comprehension", FS_SMALL)
    for xx, top in ((left + AW / 2, 0.29), (0.5, 0.46), (right + AW / 2, 0.29)):
        arrow(ax, (xx, top), (xx, 0.215), color=MUTED, lw=0.6, ls=(0, (2, 1.5)))

    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"architecture.{ext}", dpi=300)
    plt.close(fig)
    print(f"wrote {OUT / 'architecture.pdf'}")


if __name__ == "__main__":
    main()
