"""Test A (across builds): leave-one-class-out evaluation of mechanic recipes over investment."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from scout.facts import Fact, is_combat_charge
from scout.pack import _resource_variants
from tools.power.data import (
    NUMERIC_COVARIATE_KEYS,
    ScoutDB,
    XmlCovariates,
    cluster_near_duplicates,
    detect_present_covariates,
    intersect_present_covariates,
    load_corpus_index,
    load_jsonl,
    load_scout_db,
    parse_build_xml,
)
from tools.power.metrics import (
    class_bootstrap_ci,
    compute_ascendancy_power,
    is_valid_positive_number,
    matches_split,
    pairwise_auc,
    required_positive_classes,
)
from tools.power.ridge import (
    DEFAULT_LAMBDAS,
    RECIPE_LAMBDAS,
    RidgeModel,
    fit_ridge,
    precompute_gram,
    predict_ridge,
    solve_ridge_from_gram,
    standardize_fit,
)

PRIMARY_SNAPSHOT = "2026-12-23"
MIN_LEVEL = 90
MAX_RECIPE_FEATURES = 40
MIN_RECIPE_BUILDS = 15
MIN_RECIPE_CLASSES = 3

_PRODUCER_OPS = frozenset({"produce", "inflict", "share", "gain_from_player"})
_PAYOFF_OPS = frozenset({"consume", "payoff_after", "scale_per", "require", "raise_max"})


@dataclass
class BuildEntry:
    id: str
    snapshot: str
    class_name: str
    ascendancy: str
    level: int
    league_type: str | None
    main_skill: str
    base_skill: str
    dps: float
    ehp: float
    phys_hit: float
    ele_hit: float
    covariates: dict[str, Any]
    equipped_unique_ids: frozenset[str]
    recipes: frozenset[str]
    power: float = 0.0
    damage_rank: float = 0.0
    survival_rank: float = 0.0
    proven_strong: bool = False


def extract_build_recipes(
    piece_uids: Sequence[str] | set[str],
    facts_by_uid: Mapping[str, Sequence[Fact]],
    all_combat_charges: Sequence[str],
) -> frozenset[str]:
    """Extract binary mechanic facts and cross-piece producer->payoff pairs for a build."""
    feats: set[str] = set()
    producers: dict[str, set[str]] = defaultdict(set)
    payoffs: dict[str, set[str]] = defaultdict(set)

    for uid in piece_uids:
        for f in facts_by_uid.get(uid, ()):
            if f.op == "grant_skill":
                continue
            feats.add(f"fact:{f.actor}:{f.op}:{f.resource}")
            variants = _resource_variants(f.resource, all_combat_charges)
            if f.op in _PRODUCER_OPS:
                for vr in variants:
                    producers[vr].add(uid)
            if f.op in _PAYOFF_OPS:
                for vr in variants:
                    payoffs[vr].add(uid)

    for res, prod_uids in producers.items():
        pay_uids = payoffs.get(res)
        if not pay_uids:
            continue
        # Require two distinct pieces (one producing, a different one paying off)
        if len(prod_uids) >= 2 or len(pay_uids) >= 2 or prod_uids != pay_uids:
            feats.add(f"pair:{res}")

    return frozenset(feats)


def _all_combat_charges(facts_by_uid: Mapping[str, Sequence[Fact]]) -> tuple[str, ...]:
    charges = {"power_charge", "frenzy_charge", "endurance_charge"}
    for flist in facts_by_uid.values():
        for f in flist:
            if is_combat_charge(f.resource):
                charges.add(f.resource)
    return tuple(sorted(charges))


def _resolve_base_row(row: Mapping[str, Any]) -> tuple[dict[str, float] | None, str | None]:
    if row.get("error"):
        return None, "error"
    dps = row.get("dps")
    if not is_valid_positive_number(dps):
        return None, "invalid_dps"
    ehp = row.get("ehp")
    phys = row.get("phys_hit")
    ele = row.get("ele_hit")
    if isinstance(ele, dict):
        vals = [v for v in ele.values() if is_valid_positive_number(v)]
        ele = min(vals) if vals else None
    if not (is_valid_positive_number(ehp) and is_valid_positive_number(phys) and is_valid_positive_number(ele)):
        return None, "invalid_survival"
    return {
        "dps": float(dps),
        "ehp": float(ehp),
        "phys_hit": float(phys),
        "ele_hit": float(ele),
    }, None


def _select_base_design(
    train_builds: Sequence[BuildEntry],
    allowed_covs: set[str] | None = None,
) -> tuple[list[str], list[str], dict[str, float], list[str]]:
    """Build baseline investment feature schema strictly from training builds."""
    present = detect_present_covariates([b.covariates for b in train_builds])
    if allowed_covs is not None:
        present &= allowed_covs

    num_keys = [k for k in NUMERIC_COVARIATE_KEYS if k in present]
    imp_means: dict[str, float] = {}
    for k in num_keys:
        vals = [float(b.covariates[k]) for b in train_builds if b.covariates.get(k) is not None]
        imp_means[k] = (sum(vals) / len(vals)) if vals else 0.0

    league_cats: list[str] = []
    if "league_type" in present:
        cats = sorted({
            str(b.covariates["league_type"])
            for b in train_builds
            if b.covariates.get("league_type") not in (None, "")
        })
        if len(cats) >= 2:
            league_cats = cats

    feature_names = list(num_keys) + [f"league_type:{c}" for c in league_cats]
    return feature_names, num_keys, imp_means, league_cats


def _encode_matrix(
    builds: Sequence[BuildEntry],
    num_keys: Sequence[str],
    imp_means: Mapping[str, float],
    league_cats: Sequence[str],
    recipe_names: Sequence[str] = (),
) -> list[list[float]]:
    X: list[list[float]] = []
    for b in builds:
        row: list[float] = []
        cov = b.covariates
        for k in num_keys:
            v = cov.get(k)
            row.append(float(v) if v is not None else imp_means[k])
        lt = cov.get("league_type")
        for c in league_cats:
            row.append(1.0 if lt == c else 0.0)
        recs = b.recipes
        for rname in recipe_names:
            row.append(1.0 if rname in recs else 0.0)
        X.append(row)
    return X


def _select_recipes_in_fold(
    train_builds: Sequence[BuildEntry],
    residuals: Sequence[float],
    min_builds: int = MIN_RECIPE_BUILDS,
    min_classes: int = MIN_RECIPE_CLASSES,
    max_features: int = MAX_RECIPE_FEATURES,
) -> list[str]:
    """Select at most max_features eligible mechanic facts/pairs strictly inside training builds."""
    n = len(train_builds)
    if n < min_builds:
        return []

    feat_counts: Counter[str] = Counter()
    feat_classes: dict[str, set[str]] = defaultdict(set)
    feat_indices: dict[str, list[int]] = defaultdict(list)

    for idx, b in enumerate(train_builds):
        cls_name = b.class_name
        for r in b.recipes:
            feat_counts[r] += 1
            feat_classes[r].add(cls_name)
            feat_indices[r].append(idx)

    # Precompute residual mean & variance once
    r_mean = sum(residuals) / n
    r_centered = [r - r_mean for r in residuals]
    r_ss = sum(rc * rc for rc in r_centered)

    scored: list[tuple[float, int, str]] = []
    for fname, cnt in feat_counts.items():
        if cnt < min_builds or cnt >= n:
            continue
        if len(feat_classes[fname]) < min_classes:
            continue
        if r_ss <= 1e-18:
            abs_corr = 0.0
        else:
            # Binary feature x in {0, 1}: sum(x * rc) = sum(rc[i] for i where x_i == 1)
            dot = sum(r_centered[i] for i in feat_indices[fname])
            x_ss = cnt * (1.0 - cnt / n)
            denom = math.sqrt(max(x_ss * r_ss, 1e-18))
            abs_corr = abs(dot / denom)
        scored.append((abs_corr, cnt, fname))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [fname for _, _, fname in scored[:max_features]]


def _hierarchical_auc_from_preds(
    builds: Sequence[BuildEntry],
    preds: Sequence[float],
    same_skill: bool = False,
) -> tuple[float | None, dict[str, float], dict[str, dict[str, Any]], int]:
    """Aggregate pairwise AUC within ascendancy, then class, then overall."""
    by_class_asc: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for i, b in enumerate(builds):
        by_class_asc[b.class_name][b.ascendancy].append(i)

    class_aucs: dict[str, float] = {}
    asc_details: dict[str, dict[str, Any]] = {}
    total_pairs = 0

    for cls_name in sorted(by_class_asc):
        asc_vals: list[float] = []
        for asc_name in sorted(by_class_asc[cls_name]):
            idxs = by_class_asc[cls_name][asc_name]
            targets = [builds[i].power for i in idxs]
            scores = [preds[i] for i in idxs]
            groups = [builds[i].base_skill.lower() for i in idxs] if same_skill else None
            auc, pairs = pairwise_auc(targets, scores, groups=groups)
            asc_details[asc_name] = {"class": cls_name, "auc": auc, "pairs": pairs, "n": len(idxs)}
            if auc is not None and pairs > 0:
                asc_vals.append(auc)
                total_pairs += pairs
        if asc_vals:
            class_aucs[cls_name] = sum(asc_vals) / len(asc_vals)

    overall = (sum(class_aucs.values()) / len(class_aucs)) if class_aucs else None
    return overall, class_aucs, asc_details, total_pairs


def _choose_lambda_base(
    train_builds: Sequence[BuildEntry],
    allowed_covs: set[str] | None,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> float:
    """Choose ridge lambda for baseline model via inner leave-one-class-out CV MSE."""
    train_classes = sorted({b.class_name for b in train_builds})
    if len(train_classes) < 2:
        return 1.0

    fold_evals = []
    for c_in in train_classes:
        in_tr = [b for b in train_builds if b.class_name != c_in]
        in_va = [b for b in train_builds if b.class_name == c_in]
        if not in_tr or not in_va:
            continue
        _, num_k, imp_m, l_cats = _select_base_design(in_tr, allowed_covs=allowed_covs)
        X_tr = _encode_matrix(in_tr, num_k, imp_m, l_cats)
        X_va = _encode_matrix(in_va, num_k, imp_m, l_cats)
        y_tr = [b.power for b in in_tr]
        kept, means, stds, Z_tr = standardize_fit(X_tr)
        y_mean, ztz, zty = precompute_gram(Z_tr, y_tr)
        fold_evals.append((in_va, kept, means, stds, y_mean, ztz, zty, X_va, len(in_tr)))

    if not fold_evals:
        return 1.0

    best_mse = float("inf")
    best_lam = float(lambdas[-1])
    for lam in lambdas:
        sq_err = 0.0
        n_va_tot = 0
        for in_va, kept, means, stds, y_mean, ztz, zty, X_va, n_tr in fold_evals:
            alpha = max(float(n_tr) * float(lam), 1e-9)
            w = solve_ridge_from_gram(ztz, zty, alpha)
            model = RidgeModel((), tuple(kept), tuple(means), tuple(stds), y_mean, tuple(w), lam, alpha)
            preds = predict_ridge(model, X_va)
            for b, p in zip(in_va, preds):
                d = b.power - p
                sq_err += d * d
                n_va_tot += 1
        mse = sq_err / max(n_va_tot, 1)
        if mse < best_mse - 1e-12 or (abs(mse - best_mse) <= 1e-12 and float(lam) > best_lam):
            best_mse = mse
            best_lam = float(lam)
    return best_lam


def _choose_lambda_recipe(
    train_builds: Sequence[BuildEntry],
    allowed_covs: set[str] | None,
    lam_base: float,
    recipe_lambdas: Sequence[float] = RECIPE_LAMBDAS,
) -> float:
    """Choose ridge penalty for recipe block via nested inner LOCO CV MSE (including +inf)."""
    train_classes = sorted({b.class_name for b in train_builds})
    if len(train_classes) < 2:
        return float("inf")

    n_outer = len(train_builds)
    fold_evals = []
    for c_in in train_classes:
        in_tr = [b for b in train_builds if b.class_name != c_in]
        in_va = [b for b in train_builds if b.class_name == c_in]
        if not in_tr or not in_va:
            continue
        base_names, num_k, imp_m, l_cats = _select_base_design(in_tr, allowed_covs=allowed_covs)
        X_tr_b = _encode_matrix(in_tr, num_k, imp_m, l_cats)
        X_va_b = _encode_matrix(in_va, num_k, imp_m, l_cats)
        y_tr = [b.power for b in in_tr]
        m_base = fit_ridge(X_tr_b, y_tr, base_names, lam=lam_base)
        p_tr_b = predict_ridge(m_base, X_tr_b)
        res_tr = [y_tr[i] - p_tr_b[i] for i in range(len(in_tr))]

        inner_min_b = min(MIN_RECIPE_BUILDS, max(3, int(math.floor(MIN_RECIPE_BUILDS * len(in_tr) / max(n_outer, 1)))))
        inner_min_c = min(MIN_RECIPE_CLASSES, max(1, len(train_classes) - 1))
        recipes = _select_recipes_in_fold(
            in_tr, res_tr, min_builds=inner_min_b, min_classes=inner_min_c, max_features=MAX_RECIPE_FEATURES
        )
        X_tr_f = _encode_matrix(in_tr, num_k, imp_m, l_cats, recipes)
        X_va_f = _encode_matrix(in_va, num_k, imp_m, l_cats, recipes)

        kept_b, means_b, stds_b, Z_b = standardize_fit(X_tr_b)
        ym_b, ztz_b, zty_b = precompute_gram(Z_b, y_tr)
        kept_f, means_f, stds_f, Z_f = standardize_fit(X_tr_f)
        ym_f, ztz_f, zty_f = precompute_gram(Z_f, y_tr)

        fold_evals.append((
            in_va, len(base_names), len(in_tr),
            kept_b, means_b, stds_b, ym_b, ztz_b, zty_b, X_va_b,
            kept_f, means_f, stds_f, ym_f, ztz_f, zty_f, X_va_f,
        ))

    if not fold_evals:
        return float("inf")

    best_mse = float("inf")
    best_lam = float("inf")
    for lam_r in recipe_lambdas:
        sq_err = 0.0
        n_va_tot = 0
        for (
            in_va, n_base_raw, n_tr,
            kb, mb, sb, ymb, ztzb, ztyb, Xvab,
            kf, mf, sf, ymf, ztzf, ztyf, Xvaf,
        ) in fold_evals:
            alpha_b = max(float(n_tr) * float(lam_base), 1e-9)
            if math.isinf(lam_r):
                w = solve_ridge_from_gram(ztzb, ztyb, alpha_b)
                model = RidgeModel((), tuple(kb), tuple(mb), tuple(sb), ymb, tuple(w), lam_r, alpha_b)
                preds = predict_ridge(model, Xvab)
            else:
                alpha_r = max(float(n_tr) * float(lam_r), 1e-9)
                alphas = [alpha_b if idx < n_base_raw else alpha_r for idx in kf]
                w = solve_ridge_from_gram(ztzf, ztyf, alphas)
                model = RidgeModel((), tuple(kf), tuple(mf), tuple(sf), ymf, tuple(w), lam_r, alpha_r)
                preds = predict_ridge(model, Xvaf)
            for b, p in zip(in_va, preds):
                d = b.power - p
                sq_err += d * d
                n_va_tot += 1
        mse = sq_err / max(n_va_tot, 1)
        if mse < best_mse - 1e-12 or (abs(mse - best_mse) <= 1e-12 and float(lam_r) > best_lam):
            best_mse = mse
            best_lam = float(lam_r)
    return best_lam


def _run_loco_test_a(
    builds: Sequence[BuildEntry],
    allowed_covs: set[str] | None = None,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> dict[str, Any]:
    """Run leave-one-class-out evaluation on a list of clustered BuildEntry objects."""
    if not builds:
        return {
            "n_clusters": 0,
            "n_classes": 0,
            "n_ascendancies": 0,
            "n_pairs": 0,
            "auc_base": None,
            "auc_full": None,
            "delta": None,
            "class_results": {},
            "ascendancy_results": {},
            "same_skill": {
                "auc_base": None,
                "auc_full": None,
                "delta": None,
                "n_classes": 0,
                "n_pairs": 0,
                "class_deltas": {},
            },
            "fold_models": {},
        }

    classes = sorted({b.class_name for b in builds})
    if len(classes) < 2:
        return {
            "n_clusters": len(builds),
            "n_classes": len(classes),
            "n_ascendancies": len({b.ascendancy for b in builds}),
            "n_pairs": 0,
            "auc_base": None,
            "auc_full": None,
            "delta": None,
            "class_results": {},
            "ascendancy_results": {},
            "same_skill": {
                "auc_base": None,
                "auc_full": None,
                "delta": None,
                "n_classes": 0,
                "n_pairs": 0,
                "class_deltas": {},
            },
            "fold_models": {},
        }

    preds_base: dict[str, float] = {}
    preds_full: dict[str, float] = {}
    fold_models: dict[str, dict[str, Any]] = {}

    for c_out in classes:
        train = [b for b in builds if b.class_name != c_out]
        test = [b for b in builds if b.class_name == c_out]
        y_train = [b.power for b in train]

        # 1. Baseline (investment only) — strictly inside training classes
        base_names, num_k, imp_m, l_cats = _select_base_design(train, allowed_covs=allowed_covs)
        lam_base = _choose_lambda_base(train, allowed_covs=allowed_covs, lambdas=lambdas)
        X_tr_base = _encode_matrix(train, num_k, imp_m, l_cats)
        X_te_base = _encode_matrix(test, num_k, imp_m, l_cats)
        base_model = fit_ridge(X_tr_base, y_train, base_names, lam=lam_base)

        p_tr_base = predict_ridge(base_model, X_tr_base)
        p_te_base = predict_ridge(base_model, X_te_base)

        # 2. Recipe feature selection — strictly inside training classes
        res_tr = [y_train[i] - p_tr_base[i] for i in range(len(train))]
        selected_recipes = _select_recipes_in_fold(
            train,
            res_tr,
            min_builds=MIN_RECIPE_BUILDS,
            min_classes=MIN_RECIPE_CLASSES,
            max_features=MAX_RECIPE_FEATURES,
        )

        # 3. Full model (investment + selected <= 40 recipes) — strictly inside training classes
        if selected_recipes:
            lam_recipe = _choose_lambda_recipe(train, allowed_covs=allowed_covs, lam_base=lam_base)
            full_names = list(base_names) + list(selected_recipes)
            col_lams = [lam_base] * len(base_names) + [lam_recipe] * len(selected_recipes)
            X_tr_full = _encode_matrix(train, num_k, imp_m, l_cats, selected_recipes)
            X_te_full = _encode_matrix(test, num_k, imp_m, l_cats, selected_recipes)
            full_model = fit_ridge(X_tr_full, y_train, full_names, lam=lam_recipe, col_lams=col_lams)
            p_te_full = predict_ridge(full_model, X_te_full)
        else:
            full_model = base_model
            p_te_full = list(p_te_base)

        for b, pb, pf in zip(test, p_te_base, p_te_full):
            preds_base[b.id] = pb
            preds_full[b.id] = pf

        fold_models[c_out] = {
            "base": base_model.to_dict(),
            "full": full_model.to_dict(),
            "selected_recipes": list(selected_recipes),
            "n_selected_recipes": len(selected_recipes),
            "n_train": len(train),
            "n_test": len(test),
        }

    ordered_pb = [preds_base[b.id] for b in builds]
    ordered_pf = [preds_full[b.id] for b in builds]

    auc_base, cls_base, asc_base, pairs_all = _hierarchical_auc_from_preds(builds, ordered_pb, same_skill=False)
    auc_full, cls_full, asc_full, _ = _hierarchical_auc_from_preds(builds, ordered_pf, same_skill=False)

    class_results: dict[str, dict[str, Any]] = {}
    for cls_name in sorted(set(cls_base) & set(cls_full)):
        class_results[cls_name] = {
            "auc_base": cls_base[cls_name],
            "auc_full": cls_full[cls_name],
            "delta": cls_full[cls_name] - cls_base[cls_name],
        }

    asc_results: dict[str, dict[str, Any]] = {}
    for asc_name in sorted(asc_base):
        ab = asc_base[asc_name]
        af = asc_full[asc_name]
        d = (af["auc"] - ab["auc"]) if (ab["auc"] is not None and af["auc"] is not None) else None
        asc_results[asc_name] = {
            "class": ab["class"],
            "n": ab["n"],
            "pairs": ab["pairs"],
            "auc_base": ab["auc"],
            "auc_full": af["auc"],
            "delta": d,
        }

    ss_base, ss_cls_base, _, ss_pairs = _hierarchical_auc_from_preds(builds, ordered_pb, same_skill=True)
    ss_full, ss_cls_full, _, _ = _hierarchical_auc_from_preds(builds, ordered_pf, same_skill=True)
    ss_cls_deltas = {
        c: ss_cls_full[c] - ss_cls_base[c]
        for c in sorted(set(ss_cls_base) & set(ss_cls_full))
    }

    delta = (auc_full - auc_base) if (auc_base is not None and auc_full is not None) else None
    ss_delta = (ss_full - ss_base) if (ss_base is not None and ss_full is not None) else None

    return {
        "n_clusters": len(builds),
        "n_classes": len(class_results),
        "n_ascendancies": sum(1 for v in asc_results.values() if v["auc_base"] is not None),
        "n_pairs": pairs_all,
        "auc_base": auc_base,
        "auc_full": auc_full,
        "delta": delta,
        "class_results": class_results,
        "ascendancy_results": asc_results,
        "same_skill": {
            "auc_base": ss_base,
            "auc_full": ss_full,
            "delta": ss_delta,
            "n_classes": len(ss_cls_deltas),
            "n_pairs": ss_pairs,
            "class_deltas": ss_cls_deltas,
        },
        "fold_models": fold_models,
    }


def _recompute_power_copy(builds: Sequence[BuildEntry]) -> list[BuildEntry]:
    """Return shallow copies of builds with within-ascendancy power recomputed."""
    pwr_map = compute_ascendancy_power([
        {
            "id": b.id,
            "ascendancy": b.ascendancy,
            "dps": b.dps,
            "ehp": b.ehp,
            "phys_hit": b.phys_hit,
            "ele_hit": b.ele_hit,
        }
        for b in builds
    ])
    out: list[BuildEntry] = []
    for b in builds:
        p = pwr_map[b.id]
        out.append(BuildEntry(
            id=b.id,
            snapshot=b.snapshot,
            class_name=b.class_name,
            ascendancy=b.ascendancy,
            level=b.level,
            league_type=b.league_type,
            main_skill=b.main_skill,
            base_skill=b.base_skill,
            dps=b.dps,
            ehp=b.ehp,
            phys_hit=b.phys_hit,
            ele_hit=b.ele_hit,
            covariates=b.covariates,
            equipped_unique_ids=b.equipped_unique_ids,
            recipes=b.recipes,
            power=p["power"],
            damage_rank=p["damage_rank"],
            survival_rank=p["survival_rank"],
            proven_strong=p["proven_strong"],
        ))
    return out


def _is_eviscerate(b: BuildEntry) -> bool:
    return b.base_skill.strip().lower() == "eviscerate" or b.main_skill.strip().lower() == "eviscerate"


def evaluate_test_a_mode(
    scout_db: ScoutDB,
    corpus_meta: Mapping[tuple[str, str], Mapping[str, Any]],
    corpus_entries_by_id: Mapping[str, Sequence[tuple[str, Path]]],
    base_rows_for_mode: Mapping[str, Mapping[str, Any]],
    split: str,
    mode: str,
    snapshot: str | None = None,
    seed: int = 20261224,
    n_boot: int = 10_000,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
    include_fold_models: bool = False,
) -> dict[str, Any]:
    """Run full Test A protocol evaluation for a single measurement mode ('strict' or 'exported')."""
    # 1. Determine snapshot filter
    all_db_builds = list(scout_db.builds.values())
    if snapshot is not None:
        selected_snaps = {snapshot}
    else:
        matched_snaps = {
            b["snapshot"]
            for b in all_db_builds
            if b["id"] in base_rows_for_mode and b["snapshot"]
        }
        if PRIMARY_SNAPSHOT in matched_snaps and len(matched_snaps) > 1:
            selected_snaps = {PRIMARY_SNAPSHOT}
        else:
            selected_snaps = matched_snaps if matched_snaps else {b["snapshot"] for b in all_db_builds}

    # 2. Filter eligible builds & track unknown builds
    eligible_ids: list[str] = []
    filtered_out: Counter[str] = Counter()
    unknown_reasons: Counter[str] = Counter()
    unknown_ids: list[str] = []

    all_charges = _all_combat_charges(scout_db.facts_by_uid)
    resolved_entries: dict[str, BuildEntry] = {}

    for b in sorted(all_db_builds, key=lambda x: x["id"]):
        bid = b["id"]
        snap = b["snapshot"]
        if selected_snaps and snap not in selected_snaps:
            filtered_out["other_snapshot"] += 1
            continue

        asc = str(b["ascendancy"] or "").strip()
        if not asc or asc.lower() == "none":
            filtered_out["unascended"] += 1
            continue

        # Check index.json metadata for flags/duplicates/level/pointsSpent/leagueType
        cmeta = corpus_meta.get((snap, bid))
        if cmeta is None and bid in corpus_entries_by_id:
            # Fallback if snapshot name differed between db and corpus
            first_snap = corpus_entries_by_id[bid][0][0]
            cmeta = corpus_meta.get((first_snap, bid))

        if cmeta is not None:
            if cmeta.get("flags"):
                filtered_out["flagged"] += 1
                continue
            if cmeta.get("duplicateOf"):
                filtered_out["duplicate_flag"] += 1
                continue

        level = int(b["level"]) if b.get("level") is not None else 0
        if level < MIN_LEVEL:
            filtered_out["below_level_90"] += 1
            continue

        if not matches_split(asc, split):
            filtered_out["other_split"] += 1
            continue

        eligible_ids.append(bid)

        brow = base_rows_for_mode.get(bid)
        if brow is None:
            unknown_reasons["missing_in_base"] += 1
            unknown_ids.append(bid)
            continue

        parsed_metrics, err_reason = _resolve_base_row(brow)
        if parsed_metrics is None:
            unknown_reasons[err_reason or "unknown"] += 1
            unknown_ids.append(bid)
            continue

        # Parse XML investment covariates (active item set only)
        xml_path = cmeta.get("_xml_path") if cmeta is not None else None
        if xml_path is None and bid in corpus_entries_by_id:
            for cs, xp in corpus_entries_by_id[bid]:
                if xp.is_file() and (cs == snap or not selected_snaps):
                    xml_path = xp
                    break

        base_skill = str(brow.get("skill") or b["main_skill"] or "").strip()
        xml_cov = XmlCovariates()
        if xml_path is not None and Path(xml_path).is_file():
            try:
                xml_cov = parse_build_xml(Path(xml_path).read_text(encoding="utf-8"), main_skill_name=base_skill)
            except ET.ParseError:
                unknown_reasons["xml_parse_error"] += 1
                unknown_ids.append(bid)
                continue

        cov = xml_cov.numeric_dict()
        if cov["level"] is None:
            cov["level"] = float(level)
        if cov["points_spent"] is None and cmeta is not None and cmeta.get("pointsSpent") is not None:
            cov["points_spent"] = float(cmeta["pointsSpent"])
        lt = xml_cov.league_type or (cmeta.get("leagueType") if cmeta is not None else None) or b.get("league_type")
        cov["league_type"] = str(lt) if lt not in (None, "") else None
        cov["has_rune_schema"] = xml_cov.has_rune_schema

        pieces = scout_db.build_pieces.get(bid, set())
        recipes = extract_build_recipes(pieces, scout_db.facts_by_uid, all_charges)

        resolved_entries[bid] = BuildEntry(
            id=bid,
            snapshot=snap,
            class_name=str(b["class"] or ""),
            ascendancy=asc,
            level=level,
            league_type=cov["league_type"],
            main_skill=str(b["main_skill"] or ""),
            base_skill=base_skill,
            dps=parsed_metrics["dps"],
            ehp=parsed_metrics["ehp"],
            phys_hit=parsed_metrics["phys_hit"],
            ele_hit=parsed_metrics["ele_hit"],
            covariates=cov,
            equipped_unique_ids=xml_cov.equipped_unique_ids,
            recipes=recipes,
        )

    # Track base.jsonl rows whose build IDs aren't in scout.db
    unmatched_base = sum(1 for bid in base_rows_for_mode if bid not in scout_db.builds)

    # 3. Near-duplicate clustering (>= 3 shared equipped item Unique IDs count as one)
    rep_ids, clusters, _ = cluster_near_duplicates(
        list(resolved_entries.keys()),
        {bid: e.equipped_unique_ids for bid, e in resolved_entries.items()},
        min_shared_uids=3,
    )
    clustered = _recompute_power_copy([resolved_entries[bid] for bid in rep_ids])

    # If multiple snapshots are present in clustered builds, intersect covariates present in all snapshots
    by_snap: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in clustered:
        by_snap[b.snapshot].append(b.covariates)
    allowed_covs: set[str] | None = None
    if len(by_snap) > 1:
        allowed_covs = set(intersect_present_covariates(list(by_snap.values())))

    # 4. Run LOCO on full clustered set
    loco = _run_loco_test_a(clustered, allowed_covs=allowed_covs, lambdas=lambdas)

    # 5. Class bootstrap CI
    class_deltas = [v["delta"] for _, v in sorted(loco["class_results"].items())]
    boot = class_bootstrap_ci(class_deltas, n_boot=n_boot, seed=seed)
    pos_classes = sum(1 for d in class_deltas if d > 0.0)
    n_eval_classes = len(class_deltas)

    # 6. Without Eviscerate builds
    no_evis_builds = [b for b in clustered if not _is_eviscerate(b)]
    n_evis_removed = len(clustered) - len(no_evis_builds)
    if n_evis_removed == 0:
        no_evis_res = {
            "n_clusters": loco["n_clusters"],
            "n_classes": loco["n_classes"],
            "n_pairs": loco["n_pairs"],
            "auc_base": loco["auc_base"],
            "auc_full": loco["auc_full"],
            "delta": loco["delta"],
        }
    else:
        no_evis_re = _recompute_power_copy(no_evis_builds)
        no_evis_loco = _run_loco_test_a(no_evis_re, allowed_covs=allowed_covs, lambdas=lambdas)
        no_evis_res = {
            "n_clusters": no_evis_loco["n_clusters"],
            "n_classes": no_evis_loco["n_classes"],
            "n_pairs": no_evis_loco["n_pairs"],
            "auc_base": no_evis_loco["auc_base"],
            "auc_full": no_evis_loco["auc_full"],
            "delta": no_evis_loco["delta"],
        }

    # 7. Evaluate the 5 frozen protocol conditions
    conditions: dict[str, dict[str, Any]] = {}

    # Condition 1: recipes add >= 0.03 AUC over baseline
    if loco["delta"] is None or n_eval_classes == 0 or loco["n_pairs"] == 0:
        conditions["delta_ge_0.03"] = {"status": "FAIL (insufficient)", "pass": False, "value": None, "threshold": 0.03}
    else:
        ok = loco["delta"] >= 0.03
        conditions["delta_ge_0.03"] = {"status": "PASS" if ok else "FAIL", "pass": ok, "value": loco["delta"], "threshold": 0.03}

    # Condition 2: class-bootstrap 95% lower bound > 0
    if boot is None:
        conditions["bootstrap_ci95_low_gt_0"] = {"status": "FAIL (insufficient)", "pass": False, "value": None, "threshold": 0.0}
    else:
        ok = boot["ci95_low"] > 0.0
        conditions["bootstrap_ci95_low_gt_0"] = {"status": "PASS" if ok else "FAIL", "pass": ok, "value": boot["ci95_low"], "threshold": 0.0}

    # Condition 3: positive in >= 7 of 10 classes
    req_pos = required_positive_classes(n_eval_classes, 7, 10)
    if n_eval_classes < req_pos:
        conditions["positive_classes_ge_7_of_10"] = {
            "status": "FAIL (insufficient)",
            "pass": False,
            "value": pos_classes,
            "n_classes": n_eval_classes,
            "required": req_pos,
        }
    else:
        ok = pos_classes >= req_pos
        conditions["positive_classes_ge_7_of_10"] = {
            "status": "PASS" if ok else "FAIL",
            "pass": ok,
            "value": pos_classes,
            "n_classes": n_eval_classes,
            "required": req_pos,
        }

    # Condition 4: still positive without Eviscerate builds
    if no_evis_res["delta"] is None or no_evis_res["n_classes"] == 0 or no_evis_res["n_pairs"] == 0:
        conditions["no_eviscerate_positive"] = {
            "status": "FAIL (insufficient)",
            "pass": False,
            "value": None,
            "n_eviscerate_removed": n_evis_removed,
        }
    else:
        ok = no_evis_res["delta"] > 0.0
        conditions["no_eviscerate_positive"] = {
            "status": "PASS" if ok else "FAIL",
            "pass": ok,
            "value": no_evis_res["delta"],
            "n_eviscerate_removed": n_evis_removed,
        }

    # Condition 5: still positive on same-skill pairs
    ss = loco["same_skill"]
    if ss["delta"] is None or ss["n_classes"] == 0 or ss["n_pairs"] == 0:
        conditions["same_skill_positive"] = {
            "status": "FAIL (insufficient)",
            "pass": False,
            "value": None,
            "n_pairs": ss["n_pairs"],
            "n_classes": ss["n_classes"],
        }
    else:
        ok = ss["delta"] > 0.0
        conditions["same_skill_positive"] = {
            "status": "PASS" if ok else "FAIL",
            "pass": ok,
            "value": ss["delta"],
            "n_pairs": ss["n_pairs"],
            "n_classes": ss["n_classes"],
        }

    overall_pass = all(c["pass"] for c in conditions.values())

    result: dict[str, Any] = {
        "mode": mode,
        "split": split,
        "snapshots": sorted(selected_snaps),
        "verdict": "PASS" if overall_pass else "FAIL",
        "pass": overall_pass,
        "counts": {
            "builds_eligible": len(eligible_ids),
            "builds_resolved": len(resolved_entries),
            "builds_unknown": len(unknown_ids),
            "unknown_reasons": dict(sorted(unknown_reasons.items())),
            "unmatched_in_db": unmatched_base,
            "filtered_out": dict(sorted(filtered_out.items())),
            "clusters": len(clusters),
            "duplicate_clusters_merged": len(resolved_entries) - len(clusters),
            "proven_strong": sum(1 for b in clustered if b.proven_strong),
            "classes": n_eval_classes,
            "ascendancies": loco["n_ascendancies"],
            "pairs": loco["n_pairs"],
            "same_skill_pairs": ss["n_pairs"],
            "eviscerate_removed": n_evis_removed,
        },
        "metrics": {
            "auc_base": loco["auc_base"],
            "auc_full": loco["auc_full"],
            "delta": loco["delta"],
            "bootstrap": boot,
            "positive_classes": pos_classes,
            "no_eviscerate": no_evis_res,
            "same_skill": ss,
        },
        "conditions": conditions,
        "class_results": loco["class_results"],
        "ascendancy_results": loco["ascendancy_results"],
        "unknown_build_ids": sorted(unknown_ids),
    }
    if include_fold_models:
        result["fold_models"] = loco["fold_models"]
    return result


def evaluate_transfer_a(
    train_builds: Sequence[BuildEntry],
    transfer_builds: Sequence[BuildEntry],
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> dict[str, Any]:
    """Train on main snapshot and evaluate transfer on older-patch snapshot using shared fields only."""
    if not train_builds or not transfer_builds:
        return {"n_train": len(train_builds), "n_transfer": len(transfer_builds), "auc_base": None, "auc_full": None, "delta": None, "shared_covariates": []}

    shared = set(intersect_present_covariates([
        [b.covariates for b in train_builds],
        [b.covariates for b in transfer_builds],
    ]))
    y_tr = [b.power for b in train_builds]
    base_names, num_k, imp_m, l_cats = _select_base_design(train_builds, allowed_covs=shared)
    lam_base = _choose_lambda_base(train_builds, allowed_covs=shared, lambdas=lambdas)
    X_tr_b = _encode_matrix(train_builds, num_k, imp_m, l_cats)
    X_te_b = _encode_matrix(transfer_builds, num_k, imp_m, l_cats)
    m_base = fit_ridge(X_tr_b, y_tr, base_names, lam=lam_base)
    p_tr_b = predict_ridge(m_base, X_tr_b)
    p_te_b = predict_ridge(m_base, X_te_b)

    res_tr = [y_tr[i] - p_tr_b[i] for i in range(len(train_builds))]
    recipes = _select_recipes_in_fold(train_builds, res_tr)
    if recipes:
        lam_recipe = _choose_lambda_recipe(train_builds, allowed_covs=shared, lam_base=lam_base)
        col_lams = [lam_base] * len(base_names) + [lam_recipe] * len(recipes)
        m_full = fit_ridge(
            _encode_matrix(train_builds, num_k, imp_m, l_cats, recipes),
            y_tr,
            list(base_names) + recipes,
            lam=lam_recipe,
            col_lams=col_lams,
        )
        p_te_f = predict_ridge(m_full, _encode_matrix(transfer_builds, num_k, imp_m, l_cats, recipes))
    else:
        p_te_f = list(p_te_b)

    auc_b, cls_b, _, pairs = _hierarchical_auc_from_preds(transfer_builds, p_te_b)
    auc_f, cls_f, _, _ = _hierarchical_auc_from_preds(transfer_builds, p_te_f)
    delta = (auc_f - auc_b) if (auc_b is not None and auc_f is not None) else None
    return {
        "n_train": len(train_builds),
        "n_transfer": len(transfer_builds),
        "n_pairs": pairs,
        "shared_covariates": sorted(shared),
        "selected_recipes": recipes,
        "auc_base": auc_b,
        "auc_full": auc_f,
        "delta": delta,
        "class_results": {
            c: {"auc_base": cls_b[c], "auc_full": cls_f[c], "delta": cls_f[c] - cls_b[c]}
            for c in sorted(set(cls_b) & set(cls_f))
        },
    }


def run_test_a(
    db_path: Path,
    corpus_dir: Path | None,
    base_path: Path,
    split: str = "dev",
    snapshot: str | None = None,
    seed: int = 20261224,
    n_boot: int = 10_000,
    include_fold_models: bool = False,
) -> dict[str, Any]:
    """Top-level entry point for Test A across builds."""
    scout_db = load_scout_db(db_path)
    corpus_meta: dict[tuple[str, str], dict[str, Any]] = {}
    corpus_entries: dict[str, list[tuple[str, Path]]] = {}
    if corpus_dir is not None and corpus_dir.is_dir():
        corpus_meta, corpus_entries = load_corpus_index(corpus_dir)

    base_rows = load_jsonl(base_path)
    by_mode: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in base_rows:
        bid = row.get("id")
        if not bid:
            continue
        m = str(row.get("mode") or "strict").strip().lower()
        by_mode[m][str(bid)] = row

    strict_res = evaluate_test_a_mode(
        scout_db=scout_db,
        corpus_meta=corpus_meta,
        corpus_entries_by_id=corpus_entries,
        base_rows_for_mode=by_mode.get("strict", {}),
        split=split,
        mode="strict",
        snapshot=snapshot,
        seed=seed,
        n_boot=n_boot,
        include_fold_models=include_fold_models,
    )

    sensitivity: dict[str, Any] = {}
    if "exported" in by_mode:
        sensitivity["exported"] = evaluate_test_a_mode(
            scout_db=scout_db,
            corpus_meta=corpus_meta,
            corpus_entries_by_id=corpus_entries,
            base_rows_for_mode=by_mode["exported"],
            split=split,
            mode="exported",
            snapshot=snapshot,
            seed=seed,
            n_boot=n_boot,
            include_fold_models=include_fold_models,
        )

    return {
        "test": "A",
        "protocol_version": "v1",
        "split": split,
        "seed": seed,
        "verdict": strict_res["verdict"],
        "pass": strict_res["pass"],
        "main": strict_res,
        "sensitivity": sensitivity,
    }
