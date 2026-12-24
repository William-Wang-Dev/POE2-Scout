"""Pure-stdlib standardised ridge regression with Cholesky solver."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

DEFAULT_LAMBDAS: tuple[float, ...] = (1e-3, 1e-2, 0.05, 0.2, 1.0, 5.0, 25.0, 100.0, 500.0)
RECIPE_LAMBDAS: tuple[float, ...] = (1e-2, 0.05, 0.2, 1.0, 5.0, 25.0, 100.0, float("inf"))


def _json_safe_float(val: float) -> float | str:
    if math.isinf(val):
        return "inf" if val > 0 else "-inf"
    return val


@dataclass(frozen=True)
class RidgeModel:
    feature_names: tuple[str, ...]
    kept_indices: tuple[int, ...]
    means: tuple[float, ...]
    stds: tuple[float, ...]
    intercept: float
    weights: tuple[float, ...]
    lam: float
    alpha: float

    def to_dict(self) -> dict:
        return {
            "feature_names": list(self.feature_names),
            "kept_indices": list(self.kept_indices),
            "means": list(self.means),
            "stds": list(self.stds),
            "intercept": self.intercept,
            "weights": list(self.weights),
            "lam": _json_safe_float(self.lam),
            "alpha": _json_safe_float(self.alpha),
        }


def _cholesky_solve(a: list[list[float]], b: Sequence[float]) -> list[float]:
    """Solve SPD system A x = b via Cholesky factorization A = L L^T."""
    p = len(b)
    if p == 0:
        return []
    L = [[0.0] * p for _ in range(p)]
    for i in range(p):
        row_i = L[i]
        a_i = a[i]
        for j in range(i):
            row_j = L[j]
            s = a_i[j]
            for k in range(j):
                s -= row_i[k] * row_j[k]
            row_i[j] = s / row_j[j]
        s = a_i[i]
        for k in range(i):
            s -= row_i[k] * row_i[k]
        if s <= 1e-18:
            s = 1e-18
        row_i[i] = math.sqrt(s)

    # Forward substitution: L u = b
    u = [0.0] * p
    for i in range(p):
        row_i = L[i]
        s = float(b[i])
        for k in range(i):
            s -= row_i[k] * u[k]
        u[i] = s / row_i[i]

    # Backward substitution: L^T x = u
    x = [0.0] * p
    for i in range(p - 1, -1, -1):
        s = u[i]
        for k in range(i + 1, p):
            s -= L[k][i] * x[k]
        x[i] = s / L[i][i]
    return x


def standardize_fit(
    X: Sequence[Sequence[float]],
    drop_indices: frozenset[int] = frozenset(),
) -> tuple[list[int], list[float], list[float], list[list[float]]]:
    """Compute column means/stds on X, drop constant or excluded columns, return Z."""
    n = len(X)
    if n == 0 or not X[0]:
        return [], [], [], [[] for _ in range(n)]
    p_raw = len(X[0])
    inv_n = 1.0 / n
    kept: list[int] = []
    means: list[float] = []
    stds: list[float] = []

    for j in range(p_raw):
        if j in drop_indices:
            continue
        mu = 0.0
        for i in range(n):
            mu += X[i][j]
        mu *= inv_n
        var = 0.0
        for i in range(n):
            d = X[i][j] - mu
            var += d * d
        var *= inv_n
        sd = math.sqrt(var)
        if sd > 1e-12:
            kept.append(j)
            means.append(mu)
            stds.append(sd)

    p = len(kept)
    Z: list[list[float]] = []
    for i in range(n):
        row = X[i]
        Z.append([(row[kept[c]] - means[c]) / stds[c] for c in range(p)])
    return kept, means, stds, Z


def precompute_gram(
    Z: Sequence[Sequence[float]],
    y: Sequence[float],
) -> tuple[float, list[list[float]], list[float]]:
    """Compute y_mean, Z^T Z, and Z^T (y - y_mean) once for fast multi-lambda ridge solves."""
    n = len(y)
    if n == 0:
        return 0.0, [], []
    y_mean = sum(y) / n
    p = len(Z[0]) if Z else 0
    if p == 0:
        return y_mean, [], []
    ztz = [[0.0] * p for _ in range(p)]
    zty = [0.0] * p
    for i in range(n):
        zi = Z[i]
        yc = y[i] - y_mean
        for a in range(p):
            za = zi[a]
            if za == 0.0:
                continue
            zty[a] += za * yc
            row_a = ztz[a]
            for b in range(a, p):
                row_a[b] += za * zi[b]
    for a in range(p):
        for b in range(a + 1, p):
            ztz[b][a] = ztz[a][b]
    return y_mean, ztz, zty


def solve_ridge_from_gram(
    ztz: Sequence[Sequence[float]],
    zty: Sequence[float],
    alpha: float | Sequence[float],
) -> list[float]:
    """Solve (Z^T Z + diag(alpha)) w = Z^T y_c."""
    p = len(zty)
    if p == 0:
        return []
    mat = [list(row) for row in ztz]
    if isinstance(alpha, (int, float)):
        reg = max(float(alpha), 1e-9)
        for i in range(p):
            mat[i][i] += reg
    else:
        for i in range(p):
            mat[i][i] += max(float(alpha[i]), 1e-9)
    return _cholesky_solve(mat, zty)


def fit_ridge(
    X: Sequence[Sequence[float]],
    y: Sequence[float],
    feature_names: Sequence[str],
    lam: float = 1.0,
    non_negative_cols: frozenset[int] = frozenset(),
    col_lams: Sequence[float] | None = None,
) -> RidgeModel:
    """Fit standardised ridge regression with penalty alpha_j = n * lam_j.

    Columns with lam_j == +inf are shrunk to exact 0 (dropped).
    If any raw column index in `non_negative_cols` receives a negative weight,
    it is clamped to 0 by refitting without violating columns.
    """
    n = len(y)
    if n == 0:
        return RidgeModel(
            feature_names=tuple(feature_names),
            kept_indices=(),
            means=(),
            stds=(),
            intercept=0.0,
            weights=(),
            lam=float(lam),
            alpha=0.0,
        )

    drop: set[int] = set()
    if col_lams is not None:
        for j, lj in enumerate(col_lams):
            if math.isinf(lj):
                drop.add(j)
    elif math.isinf(lam):
        drop.update(range(len(feature_names)))

    while True:
        kept, means, stds, Z = standardize_fit(X, frozenset(drop))
        y_mean, ztz, zty = precompute_gram(Z, y)
        if col_lams is not None:
            alphas = [max(float(n) * float(col_lams[j]), 1e-9) for j in kept]
            weights = solve_ridge_from_gram(ztz, zty, alphas)
            rep_alpha = max(float(n) * float(lam), 1e-9) if not math.isinf(lam) else float("inf")
        else:
            rep_alpha = max(float(n) * float(lam), 1e-9) if not math.isinf(lam) else float("inf")
            weights = solve_ridge_from_gram(ztz, zty, rep_alpha)
        if not non_negative_cols:
            break
        violating = [
            kept[c]
            for c, w in enumerate(weights)
            if kept[c] in non_negative_cols and w < 0.0
        ]
        if not violating:
            break
        drop.update(violating)

    return RidgeModel(
        feature_names=tuple(feature_names),
        kept_indices=tuple(kept),
        means=tuple(means),
        stds=tuple(stds),
        intercept=float(y_mean),
        weights=tuple(float(w) for w in weights),
        lam=float(lam),
        alpha=float(rep_alpha),
    )


def predict_ridge(model: RidgeModel, X: Sequence[Sequence[float]]) -> list[float]:
    """Predict with a fitted RidgeModel."""
    if not model.kept_indices:
        return [model.intercept] * len(X)
    kept = model.kept_indices
    means = model.means
    stds = model.stds
    weights = model.weights
    b0 = model.intercept
    k = len(kept)
    out: list[float] = []
    for row in X:
        s = b0
        for c in range(k):
            s += weights[c] * ((row[kept[c]] - means[c]) / stds[c])
        out.append(s)
    return out
