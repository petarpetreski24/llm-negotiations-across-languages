"""Statistics for PLAN.md §13: intervals, two-group tests, Holm correction, models, agreement.

Small, dependency-light helpers (numpy/scipy), plus model fits through statsmodels that return
None instead of raising when a model cannot be estimated (e.g. perfect separation in a pilot).
Resampling uses a fixed seed so reports are reproducible.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np
import pandas as pd
from scipy import stats as sps

# imported here, not inside the fits: statsmodels sets its own warning filters on import, which would
# otherwise override the silencing in _quiet
import statsmodels.api as sm
import statsmodels.formula.api as smf
from statsmodels.duration.survfunc import survdiff

SEED = 20261221
Z95 = 1.959963984540054


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion k/n."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    # rounding put the upper bound for k = n at 0.9999999999999999, below p itself (a negative error bar in the
    # pilot's figures; an interval that misses its own estimate in gate G7)
    return (max(0.0, min(p, centre - half)), min(1.0, max(p, centre + half)))


def newcombe(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float]:
    """Newcombe's hybrid score interval for p1 - p2 (method 10)."""
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    p1, p2 = k1 / n1, k2 / n2
    d = p1 - p2
    return (d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


@dataclass
class Comparison:
    """One planned contrast on one measure."""

    measure: str
    a: str
    b: str
    n_a: int
    n_b: int
    est_a: float
    est_b: float
    diff: float  # a - b
    lo: float
    hi: float
    p: float
    effect: float | None = None  # Cohen's h for proportions, Cohen's d for means
    p_holm: float | None = None

    def row(self) -> dict:
        return self.__dict__.copy()


def compare_proportions(a: Sequence[bool], b: Sequence[bool], measure: str, names=("a", "b")) -> Comparison:
    """Difference of two proportions: Newcombe interval, Fisher's exact test, Cohen's h."""
    a, b = [bool(x) for x in a], [bool(x) for x in b]
    k1, n1, k2, n2 = sum(a), len(a), sum(b), len(b)
    if not n1 or not n2:
        return Comparison(measure, *names, n1, n2, math.nan, math.nan, math.nan, math.nan, math.nan, math.nan)
    lo, hi = newcombe(k1, n1, k2, n2)
    p = sps.fisher_exact([[k1, n1 - k1], [k2, n2 - k2]]).pvalue
    p1, p2 = k1 / n1, k2 / n2
    h = 2 * math.asin(math.sqrt(p1)) - 2 * math.asin(math.sqrt(p2))
    return Comparison(measure, *names, n1, n2, p1, p2, p1 - p2, lo, hi, float(p), h)


def bootstrap_diff(a: Sequence[float], b: Sequence[float], stat: Callable = np.mean, n_boot: int = 5000,
                   seed: int = SEED) -> tuple[float, float]:
    """Percentile bootstrap interval for stat(a) - stat(b), resampling each group separately."""
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    ia = rng.integers(0, len(a), (n_boot, len(a)))
    ib = rng.integers(0, len(b), (n_boot, len(b)))
    diffs = np.apply_along_axis(stat, 1, a[ia]) - np.apply_along_axis(stat, 1, b[ib])
    return float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))


def permutation_p(a: Sequence[float], b: Sequence[float], n_perm: int = 10000, seed: int = SEED) -> float:
    """Two-sided permutation test on the difference of means."""
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    observed = abs(a.mean() - b.mean())
    pooled = np.concatenate([a, b])
    hits = 0
    for _ in range(n_perm):
        rng.shuffle(pooled)
        hits += abs(pooled[: len(a)].mean() - pooled[len(a):].mean()) >= observed - 1e-12
    return (hits + 1) / (n_perm + 1)


def compare_means(a: Sequence[float], b: Sequence[float], measure: str, names=("a", "b")) -> Comparison:
    """Difference of means: bootstrap interval, permutation p-value, Cohen's d."""
    a = np.asarray([x for x in a if x is not None and not pd.isna(x)], float)
    b = np.asarray([x for x in b if x is not None and not pd.isna(x)], float)
    if len(a) < 2 or len(b) < 2:
        ea = float(a.mean()) if len(a) else math.nan
        eb = float(b.mean()) if len(b) else math.nan
        return Comparison(measure, *names, len(a), len(b), ea, eb, ea - eb, math.nan, math.nan, math.nan)
    lo, hi = bootstrap_diff(a, b)
    sd = math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
    d = (a.mean() - b.mean()) / sd if sd > 0 else None
    return Comparison(measure, *names, len(a), len(b), float(a.mean()), float(b.mean()),
                      float(a.mean() - b.mean()), lo, hi, permutation_p(a, b), d)


def cluster_bootstrap_rate_diff(a: pd.DataFrame, b: pd.DataFrame, col: str = "misread", cluster: str = "run_id",
                                n_boot: int = 5000, seed: int = SEED) -> tuple[float, float, float, float]:
    """Rate difference for readings clustered in runs: resample whole runs. Returns (diff, lo, hi, p)."""
    rng = np.random.default_rng(seed)

    def per_run(df):
        g = df.groupby(cluster)[col].agg(["sum", "count"])
        return g["sum"].to_numpy(float), g["count"].to_numpy(float)

    sa, na = per_run(a)
    sb, nb = per_run(b)
    if len(sa) < 2 or len(sb) < 2:  # one negotiation per side gives no sampling variability to resample
        return (math.nan,) * 4
    diff = sa.sum() / na.sum() - sb.sum() / nb.sum()
    ia = rng.integers(0, len(sa), (n_boot, len(sa)))
    ib = rng.integers(0, len(sb), (n_boot, len(sb)))
    boots = sa[ia].sum(1) / na[ia].sum(1) - sb[ib].sum(1) / nb[ib].sum(1)
    p = min(1.0, 2 * min((boots <= 0).mean(), (boots >= 0).mean()))  # bootstrap sign test
    return float(diff), float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975)), float(p)


def holm(pvalues: Sequence[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values (NaN entries stay NaN and are not counted)."""
    idx = [i for i, p in enumerate(pvalues) if p is not None and not math.isnan(p)]
    m = len(idx)
    adjusted = [math.nan] * len(pvalues)
    running = 0.0
    for rank, i in enumerate(sorted(idx, key=lambda i: pvalues[i])):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


def cohen_kappa(a: Sequence, b: Sequence) -> float:
    """Cohen's kappa for two raters' labels on the same items."""
    a, b = list(a), list(b)
    if len(a) != len(b) or not a:
        raise ValueError("need two equally long, non-empty label lists")
    cats = sorted(set(a) | set(b), key=str)
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in cats)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


# ---------------------------------------------------------------- model fits (None if not estimable)


def _quiet(fn):
    def wrapper(*args, **kwargs):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                return fn(*args, **kwargs)
            except Exception as exc:  # separation, singular matrix, too few groups ...
                return {"error": f"{type(exc).__name__}: {exc}"}
    return wrapper


def _coef_table(res) -> pd.DataFrame:
    ci = res.conf_int()
    return pd.DataFrame({"coef": res.params, "lo": ci.iloc[:, 0], "hi": ci.iloc[:, 1], "p": res.pvalues})


@_quiet
def logit(formula: str, data: pd.DataFrame) -> dict:
    """Logistic regression, e.g. deal ~ C(cell_base) * pairing + model + first_mover."""
    df = data.assign(**{c: data[c].astype(int) for c in data if data[c].dtype == bool})
    outcome = formula.split("~")[0].strip()
    if df[outcome].nunique() < 2:
        return {"error": f"'{outcome}' does not vary (all {df[outcome].iloc[0]})"}
    res = smf.logit(formula, df).fit(disp=0, maxiter=200)
    table = _coef_table(res)
    if not res.mle_retvals.get("converged", True) or (table["coef"].abs() > 15).any():
        return {"error": "separation: some cell has all or no agreements; report rates with exact intervals instead"}
    return {"table": table, "n": int(res.nobs), "pseudo_r2": float(res.prsquared)}


@_quiet
def gee_logit(formula: str, data: pd.DataFrame, groups: str = "run_id") -> dict:
    """Logistic GEE with exchangeable correlation within runs (readings of one negotiation are not independent)."""
    df = data.assign(**{c: data[c].astype(int) for c in data if data[c].dtype == bool})
    res = smf.gee(formula, groups, df, family=sm.families.Binomial(), cov_struct=sm.cov_struct.Exchangeable()).fit()
    return {"table": _coef_table(res), "n": int(res.nobs), "groups": int(df[groups].nunique())}


@_quiet
def mixed(formula: str, data: pd.DataFrame, groups: str = "run_id") -> dict:
    """Linear mixed model with a random intercept per run, e.g. u_self ~ round * C(cell_base)."""
    res = smf.mixedlm(formula, data, groups=data[groups]).fit()
    return {"table": _coef_table(res), "n": int(res.nobs), "groups": int(data[groups].nunique())}


@_quiet
def cox(data: pd.DataFrame, duration: str, event: str, covariates: str) -> dict:
    """Cox model for rounds to agreement (no deal = censored), e.g. covariates 'C(cell_base) + pairing'."""
    df = data.assign(**{event: data[event].astype(int)})
    if df[event].sum() == 0:
        return {"error": f"no events ('{event}' never happens)"}
    res = smf.phreg(f"{duration} ~ {covariates}", df, status=df[event].to_numpy()).fit()
    ci = res.conf_int()
    return {"table": pd.DataFrame({"coef": res.params, "lo": ci[:, 0], "hi": ci[:, 1], "p": res.pvalues},
                                  index=res.model.exog_names), "n": int(len(df))}


def kaplan_meier(durations: Sequence[float], events: Sequence[bool]) -> pd.DataFrame:
    """Kaplan-Meier estimate of P(no agreement yet) by round, with Greenwood 95% intervals."""
    d = np.asarray(durations, float)
    e = np.asarray(events, bool)
    rows, s, var = [{"t": 0.0, "surv": 1.0, "lo": 1.0, "hi": 1.0, "at_risk": len(d)}], 1.0, 0.0
    for t in np.unique(d[e]):
        at_risk = int((d >= t).sum())
        deaths = int(((d == t) & e).sum())
        s *= 1 - deaths / at_risk
        if at_risk > deaths:
            var += deaths / (at_risk * (at_risk - deaths))
        se = s * math.sqrt(var)
        rows.append({"t": float(t), "surv": s, "lo": max(0.0, s - Z95 * se), "hi": min(1.0, s + Z95 * se),
                     "at_risk": at_risk})
    if len(d) and d.max() > rows[-1]["t"]:  # carry the curve on to the last observed round
        rows.append({**rows[-1], "t": float(d.max()), "at_risk": int((d >= d.max()).sum())})
    return pd.DataFrame(rows)


def logrank(d1, e1, d2, e2) -> float:
    """Log-rank test p-value for two groups."""
    d = np.concatenate([d1, d2]).astype(float)
    e = np.concatenate([e1, e2]).astype(int)
    g = np.array([0] * len(d1) + [1] * len(d2))
    if e.sum() == 0:
        return math.nan
    return float(survdiff(d, e, g)[1])
