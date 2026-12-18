"""Curve analyses beyond point matching.

- T1-02 ``shift_match``: two time series (or any dense curves) that are the same data shifted
  in x and/or offset in y. Grid search over the shift, then compare the high-frequency residuals
  (detrended with pre-registered windows) — copied data keeps its noise, independent runs don't.
  Every pair is reported with its unshifted and shuffled controls, not only the best shift.
- T2-03 ``noise_correlation``: the residual correlation alone, at the aligned shift, for all
  pre-registered windows (no window shopping).
- T2-02 ``refit``: refit common models (linear, power law, exponential) to a curve and report
  parameters with standard errors; ``sensitivity`` shows how a derived claim moves when each
  point is left out.
- T2-01 ``compare_external``: a paper's curve against independent reference data the user
  supplies (with source and quote); agreements and disagreements are both listed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

WINDOWS = (5, 11, 21)          # fixed before looking at any data (T2-03)


def _grid(xa: np.ndarray, xb: np.ndarray, n: int) -> np.ndarray:
    lo, hi = max(xa.min(), xb.min()), min(xa.max(), xb.max())
    return np.linspace(lo, hi, n) if hi > lo else np.array([])


def _detrend(y: np.ndarray, w: int) -> np.ndarray:
    if len(y) < w + 2:
        return y - y.mean()
    k = np.ones(w) / w
    trend = np.convolve(np.pad(y, w // 2, mode="edge"), k, mode="valid")[:len(y)]
    return np.asarray(y - trend)


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den else 0.0


@dataclass
class ShiftResult:
    shift: float
    offset: float
    rms: float
    overlap: int
    residual_corr: dict[int, float]
    controls: dict[str, float] = field(default_factory=dict)


def shift_match(a: list[tuple[float, float]], b: list[tuple[float, float]],
                max_shift_frac: float = 0.5, steps: int = 401) -> ShiftResult | None:
    """Best x-shift (and y-offset) aligning b onto a; residual correlations and controls."""
    if len(a) < 20 or len(b) < 20:
        return None
    xa, ya = np.array([p[0] for p in a]), np.array([p[1] for p in a])
    xb, yb = np.array([p[0] for p in b]), np.array([p[1] for p in b])
    oa, ob = np.argsort(xa), np.argsort(xb)
    xa, ya, xb, yb = xa[oa], ya[oa], xb[ob], yb[ob]
    span = min(np.ptp(xa), np.ptp(xb))
    best = None
    for s in np.linspace(-max_shift_frac * span, max_shift_frac * span, steps):
        g = _grid(xa, xb + s, max(len(a), len(b)))
        if len(g) < 20:
            continue
        ua, ub = np.interp(g, xa, ya), np.interp(g, xb + s, yb)
        off = float(np.median(ua - ub))
        rms = float(np.sqrt(np.mean((ua - ub - off) ** 2)))
        if best is None or rms < best[2]:
            best = (float(s), off, rms, g, ua, ub + off)
    if best is None:
        return None
    s, off, rms, g, ua, ub = best
    rc = {w: _corr(_detrend(ua, w), _detrend(ub, w)) for w in WINDOWS}
    g0 = _grid(xa, xb, len(g))
    ctrl: dict[str, float] = {}
    if len(g0) >= 20:
        u0a, u0b = np.interp(g0, xa, ya), np.interp(g0, xb, yb)
        ctrl["unshifted_residual_corr"] = _corr(_detrend(u0a, 11), _detrend(u0b, 11))
    rng = np.random.default_rng(0)
    perm = rng.permutation(len(ub))
    ctrl["shuffled_residual_corr"] = _corr(_detrend(ua, 11), _detrend(ub[perm], 11))
    return ShiftResult(s, off, rms, len(g), rc, ctrl)


def noise_correlation(a: list[tuple[float, float]], b: list[tuple[float, float]]
                      ) -> dict[int, float]:
    r = shift_match(a, b)
    return r.residual_corr if r else {}


MODELS = {
    "linear": (lambda x, p: p[0] + p[1] * x, 2),
    "power": (lambda x, p: p[0] * np.power(x, p[1]), 2),
    "exponential": (lambda x, p: p[0] * np.exp(p[1] * x), 2),
}


def refit(points: list[tuple[float, float]], model: str) -> dict[str, Any]:
    """Least-squares fit (power and exponential in log space) with standard errors."""
    x = np.array([p[0] for p in points], float)
    y = np.array([p[1] for p in points], float)
    if model == "linear":
        X, Y = np.vstack([np.ones_like(x), x]).T, y
    elif model == "power":
        keep = (x > 0) & (y > 0)
        x, y = x[keep], y[keep]
        X, Y = np.vstack([np.ones_like(x), np.log(x)]).T, np.log(y)
    elif model == "exponential":
        keep = y > 0
        x, y = x[keep], y[keep]
        X, Y = np.vstack([np.ones_like(x), x]).T, np.log(y)
    else:
        raise ValueError(f"unknown model {model}")
    if len(Y) < 3:
        raise ValueError("need at least 3 points")
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    resid = Y - X @ beta
    dof = max(1, len(Y) - 2)
    s2 = float(resid @ resid) / dof
    cov = s2 * np.linalg.inv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    a0 = float(math.exp(beta[0])) if model != "linear" else float(beta[0])
    return {"model": model, "params": [a0, float(beta[1])],
            "stderr": [float(se[0]), float(se[1])], "n": len(Y),
            "rms_resid": float(np.sqrt(s2))}


def sensitivity(points: list[tuple[float, float]], model: str, index: int = 1
                ) -> list[dict[str, Any]]:
    """Leave-one-out: how parameter ``index`` moves when each point is dropped."""
    base = refit(points, model)["params"][index]
    out = []
    for i in range(len(points)):
        sub = points[:i] + points[i + 1:]
        try:
            v = refit(sub, model)["params"][index]
        except (ValueError, np.linalg.LinAlgError):
            continue
        out.append({"dropped": points[i], "param": v, "change": v - base})
    return out


def compare_external(curve: list[tuple[float, float]], reference: list[dict[str, Any]],
                     rel_tol: float = 0.1, log_x: bool = True) -> list[dict[str, Any]]:
    """Each reference point {x, y, source, quote} vs the paper's curve interpolated at x."""
    xs = np.array([p[0] for p in curve], float)
    ys = np.array([p[1] for p in curve], float)
    o = np.argsort(xs)
    xs, ys = xs[o], ys[o]
    out = []
    for r in reference:
        x = float(r["x"])
        if not xs.min() <= x <= xs.max():
            out.append({**r, "paper": None, "verdict": "outside range"})
            continue
        if log_x and xs.min() > 0 and (ys > 0).all():
            v = float(np.exp(np.interp(np.log(x), np.log(xs), np.log(ys))))
        else:
            v = float(np.interp(x, xs, ys))
        ref = float(r["y"])
        ok = abs(v - ref) <= rel_tol * abs(ref) if ref else abs(v) <= rel_tol
        out.append({**r, "paper": v, "ratio": (v / ref) if ref else None,
                    "verdict": "consistent" if ok else "inconsistent"})
    return out
