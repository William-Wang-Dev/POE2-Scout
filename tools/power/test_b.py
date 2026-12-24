"""Test B (inside builds): ablation loss ranking by Scout link score vs piece kind only."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.power.data import (
    ScoutDB,
    XmlCovariates,
    cluster_near_duplicates,
    load_corpus_index,
    load_jsonl,
    load_scout_db,
    parse_build_xml,
)
from tools.power.links import LinkScorer
from tools.power.metrics import (
    compute_ablation_loss,
    is_valid_positive_number,
    matches_split,
    pairwise_auc,
    percentile_ranks,
    required_positive_classes,
)
from tools.power.ridge import (
    DEFAULT_LAMBDAS,
    RECIPE_LAMBDAS,
    RidgeModel,
    fit_ridge,
    predict_ridge,
)

PRIMARY_SNAPSHOT = "2026-12-23"
MIN_LEVEL = 90


@dataclass
class AblatedPiece:
    build_id: str
    uid: str
    kind: str
    loss: float
    loss_rank: float
    link_score: float


@dataclass
class BuildAblations:
    id: str
    snapshot: str
    class_name: str
    ascendancy: str
    main_skill: str
    pieces: list[AblatedPiece]


def normalize_ablate_kind(
    raw_kind: str | None,
    piece_uid: str,
    entity: Mapping[str, Any] | None = None,
    xml_cov: XmlCovariates | None = None,
    row: Mapping[str, Any] | None = None,
) -> str:
    """Normalize piece kind while preserving support_main vs support_other."""
    k = str(raw_kind or "").strip().lower()
    if k in ("support_main", "support_other"):
        return k
    if k in ("support:main", "main_support"):
        return "support_main"
    if k in ("support:other", "other_support"):
        return "support_other"

    if not k and entity is not None:
        k = str(entity.get("kind") or "").strip().lower()
    if not k and "/" in piece_uid:
        k = piece_uid.split("/", 1)[0].strip().lower()

    broad = k.split(":", 1)[0] if ":" in k else k
    if broad == "support":
        # Check explicit group flag if present in row
        if row is not None and row.get("in_main_group") is not None:
            return "support_main" if bool(row.get("in_main_group")) else "support_other"
        # Check XML socket groups when corpus is available
        if xml_cov is not None and (xml_cov.main_group_supports or xml_cov.other_group_supports):
            tokens = set()
            if entity is not None:
                if entity.get("id"):
                    tokens.add(str(entity["id"]).strip())
                if entity.get("name"):
                    tokens.add(str(entity["name"]).strip())
            if "/" in piece_uid:
                tokens.add(piece_uid.split("/", 1)[1].strip())
            if tokens & xml_cov.main_group_supports:
                return "support_main"
            if tokens & xml_cov.other_group_supports:
                return "support_other"
        return "support_other"

    return broad or "other"


def _encode_ablation_rows(
    pieces: Sequence[AblatedPiece],
    kind_vocab: Sequence[str],
    include_link: bool,
) -> list[list[float]]:
    X: list[list[float]] = []
    for p in pieces:
        row = [1.0 if p.kind == kv else 0.0 for kv in kind_vocab]
        if include_link:
            row.append(p.link_score)
        X.append(row)
    return X


def _hierarchical_build_auc(
    builds: Sequence[BuildAblations],
    preds_by_build: Mapping[str, Sequence[float]],
) -> tuple[float | None, dict[str, float], dict[str, dict[str, Any]], int, int]:
    """Average within-build AUC across builds -> ascendancies -> classes."""
    by_class_asc: dict[str, dict[str, list[BuildAblations]]] = defaultdict(lambda: defaultdict(list))
    for b in builds:
        by_class_asc[b.class_name][b.ascendancy].append(b)

    class_aucs: dict[str, float] = {}
    asc_details: dict[str, dict[str, Any]] = {}
    total_pairs = 0
    valid_builds = 0

    for cls_name in sorted(by_class_asc):
        asc_vals: list[float] = []
        for asc_name in sorted(by_class_asc[cls_name]):
            b_aucs: list[float] = []
            asc_pairs = 0
            for b in by_class_asc[cls_name][asc_name]:
                preds = preds_by_build.get(b.id)
                if preds is None:
                    continue
                losses = [p.loss for p in b.pieces]
                auc, pairs = pairwise_auc(losses, preds)
                if auc is not None and pairs > 0:
                    b_aucs.append(auc)
                    asc_pairs += pairs
                    total_pairs += pairs
                    valid_builds += 1
            mean_asc = (sum(b_aucs) / len(b_aucs)) if b_aucs else None
            asc_details[asc_name] = {
                "class": cls_name,
                "auc": mean_asc,
                "builds": len(b_aucs),
                "pairs": asc_pairs,
            }
            if mean_asc is not None:
                asc_vals.append(mean_asc)
        if asc_vals:
            class_aucs[cls_name] = sum(asc_vals) / len(asc_vals)

    overall = (sum(class_aucs.values()) / len(class_aucs)) if class_aucs else None
    return overall, class_aucs, asc_details, total_pairs, valid_builds


def _choose_lambda_b_kind(
    train_builds: Sequence[BuildAblations],
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> float:
    """Choose ridge penalty for kind-only baseline via inner LOCO CV MSE."""
    train_classes = sorted({b.class_name for b in train_builds})
    if len(train_classes) < 2:
        return 1.0

    inner_folds = []
    for c_in in train_classes:
        in_tr = [b for b in train_builds if b.class_name != c_in]
        in_va = [b for b in train_builds if b.class_name == c_in]
        if not in_tr or not in_va:
            continue
        tr_pieces = [p for b in in_tr for p in b.pieces]
        kind_vocab = sorted({p.kind for p in tr_pieces})
        feat_names = [f"kind:{k}" for k in kind_vocab]
        X_tr = _encode_ablation_rows(tr_pieces, kind_vocab, include_link=False)
        y_tr = [p.loss_rank for p in tr_pieces]
        va_encoded = {b.id: _encode_ablation_rows(b.pieces, kind_vocab, include_link=False) for b in in_va}
        inner_folds.append((in_va, feat_names, X_tr, y_tr, va_encoded))

    if not inner_folds:
        return 1.0

    best_mse = float("inf")
    best_lam = float(lambdas[-1])
    for lam in lambdas:
        sq_err = 0.0
        n_va_p = 0
        for in_va, feat_names, X_tr, y_tr, va_encoded in inner_folds:
            model = fit_ridge(X_tr, y_tr, feat_names, lam=lam)
            for b in in_va:
                preds = predict_ridge(model, va_encoded[b.id])
                for p, pr in zip(b.pieces, preds):
                    d = p.loss_rank - pr
                    sq_err += d * d
                    n_va_p += 1
        mse = sq_err / max(n_va_p, 1)
        if mse < best_mse - 1e-12 or (abs(mse - best_mse) <= 1e-12 and float(lam) > best_lam):
            best_mse = mse
            best_lam = float(lam)
    return best_lam


def _choose_lambda_b_link(
    train_builds: Sequence[BuildAblations],
    lam_kind: float,
    link_lambdas: Sequence[float] = RECIPE_LAMBDAS,
) -> float:
    """Choose ridge penalty for link_score column via inner LOCO CV MSE (including +inf)."""
    train_classes = sorted({b.class_name for b in train_builds})
    if len(train_classes) < 2:
        return float("inf")

    inner_folds = []
    for c_in in train_classes:
        in_tr = [b for b in train_builds if b.class_name != c_in]
        in_va = [b for b in train_builds if b.class_name == c_in]
        if not in_tr or not in_va:
            continue
        tr_pieces = [p for b in in_tr for p in b.pieces]
        kind_vocab = sorted({p.kind for p in tr_pieces})
        feat_names = [f"kind:{k}" for k in kind_vocab] + ["link_score"]
        n_kind = len(kind_vocab)
        nn_cols = frozenset({n_kind})
        X_tr = _encode_ablation_rows(tr_pieces, kind_vocab, include_link=True)
        y_tr = [p.loss_rank for p in tr_pieces]
        va_encoded = {b.id: _encode_ablation_rows(b.pieces, kind_vocab, include_link=True) for b in in_va}
        inner_folds.append((in_va, feat_names, n_kind, nn_cols, X_tr, y_tr, va_encoded))

    if not inner_folds:
        return float("inf")

    best_mse = float("inf")
    best_lam = float("inf")
    for lam_l in link_lambdas:
        sq_err = 0.0
        n_va_p = 0
        for in_va, feat_names, n_kind, nn_cols, X_tr, y_tr, va_encoded in inner_folds:
            col_lams = [lam_kind] * n_kind + [lam_l]
            model = fit_ridge(X_tr, y_tr, feat_names, lam=lam_l, non_negative_cols=nn_cols, col_lams=col_lams)
            for b in in_va:
                preds = predict_ridge(model, va_encoded[b.id])
                for p, pr in zip(b.pieces, preds):
                    d = p.loss_rank - pr
                    sq_err += d * d
                    n_va_p += 1
        mse = sq_err / max(n_va_p, 1)
        if mse < best_mse - 1e-12 or (abs(mse - best_mse) <= 1e-12 and float(lam_l) > best_lam):
            best_mse = mse
            best_lam = float(lam_l)
    return best_lam


def _run_loco_test_b(
    builds: Sequence[BuildAblations],
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> dict[str, Any]:
    """Run leave-one-class-out Test B evaluation."""
    if not builds:
        return {
            "n_builds_used": 0,
            "n_classes": 0,
            "n_ascendancies": 0,
            "n_pairs": 0,
            "auc_kind": None,
            "auc_full": None,
            "auc_raw_link": None,
            "delta": None,
            "class_results": {},
            "ascendancy_results": {},
            "fold_models": {},
        }

    classes = sorted({b.class_name for b in builds})
    if len(classes) < 2:
        return {
            "n_builds_used": len(builds),
            "n_classes": len(classes),
            "n_ascendancies": len({b.ascendancy for b in builds}),
            "n_pairs": 0,
            "auc_kind": None,
            "auc_full": None,
            "auc_raw_link": None,
            "delta": None,
            "class_results": {},
            "ascendancy_results": {},
            "fold_models": {},
        }

    preds_kind: dict[str, list[float]] = {}
    preds_full: dict[str, list[float]] = {}
    preds_raw: dict[str, list[float]] = {}
    fold_models: dict[str, dict[str, Any]] = {}

    for c_out in classes:
        train = [b for b in builds if b.class_name != c_out]
        test = [b for b in builds if b.class_name == c_out]
        tr_pieces = [p for b in train for p in b.pieces]
        y_tr = [p.loss_rank for p in tr_pieces]
        kind_vocab = sorted({p.kind for p in tr_pieces})

        # 1. Kind-only baseline
        lam_kind = _choose_lambda_b_kind(train, lambdas=lambdas)
        kind_names = [f"kind:{k}" for k in kind_vocab]
        X_tr_k = _encode_ablation_rows(tr_pieces, kind_vocab, include_link=False)
        kind_model = fit_ridge(X_tr_k, y_tr, kind_names, lam=lam_kind)

        # 2. Kind + Scout link_score (with non-negative link_score constraint & block penalty)
        lam_link = _choose_lambda_b_link(train, lam_kind=lam_kind)
        full_names = kind_names + ["link_score"]
        nn_cols = frozenset({len(kind_vocab)})
        col_lams = [lam_kind] * len(kind_vocab) + [lam_link]
        X_tr_f = _encode_ablation_rows(tr_pieces, kind_vocab, include_link=True)
        full_model = fit_ridge(X_tr_f, y_tr, full_names, lam=lam_link, non_negative_cols=nn_cols, col_lams=col_lams)

        for b in test:
            preds_kind[b.id] = predict_ridge(kind_model, _encode_ablation_rows(b.pieces, kind_vocab, include_link=False))
            preds_full[b.id] = predict_ridge(full_model, _encode_ablation_rows(b.pieces, kind_vocab, include_link=True))
            preds_raw[b.id] = [p.link_score for p in b.pieces]

        fold_models[c_out] = {
            "kind_only": kind_model.to_dict(),
            "full": full_model.to_dict(),
            "kind_vocab": list(kind_vocab),
            "n_train_builds": len(train),
            "n_test_builds": len(test),
            "n_train_pieces": len(tr_pieces),
        }

    auc_kind, cls_kind, asc_kind, total_pairs, valid_builds = _hierarchical_build_auc(builds, preds_kind)
    auc_full, cls_full, asc_full, _, _ = _hierarchical_build_auc(builds, preds_full)
    auc_raw, cls_raw, _, _, _ = _hierarchical_build_auc(builds, preds_raw)

    class_results: dict[str, dict[str, Any]] = {}
    for cls_name in sorted(set(cls_kind) & set(cls_full)):
        class_results[cls_name] = {
            "auc_kind": cls_kind[cls_name],
            "auc_full": cls_full[cls_name],
            "auc_raw_link": cls_raw.get(cls_name),
            "delta": cls_full[cls_name] - cls_kind[cls_name],
        }

    asc_results: dict[str, dict[str, Any]] = {}
    for asc_name in sorted(asc_kind):
        ak = asc_kind[asc_name]
        af = asc_full[asc_name]
        d = (af["auc"] - ak["auc"]) if (ak["auc"] is not None and af["auc"] is not None) else None
        asc_results[asc_name] = {
            "class": ak["class"],
            "builds": ak["builds"],
            "pairs": ak["pairs"],
            "auc_kind": ak["auc"],
            "auc_full": af["auc"],
            "delta": d,
        }

    delta = (auc_full - auc_kind) if (auc_kind is not None and auc_full is not None) else None
    return {
        "n_builds_used": valid_builds,
        "n_classes": len(class_results),
        "n_ascendancies": sum(1 for v in asc_results.values() if v["auc_kind"] is not None),
        "n_pairs": total_pairs,
        "auc_kind": auc_kind,
        "auc_full": auc_full,
        "auc_raw_link": auc_raw,
        "delta": delta,
        "class_results": class_results,
        "ascendancy_results": asc_results,
        "fold_models": fold_models,
    }


def evaluate_test_b_mode(
    scout_db: ScoutDB,
    scorer: LinkScorer,
    corpus_meta: Mapping[tuple[str, str], Mapping[str, Any]],
    corpus_entries_by_id: Mapping[str, Sequence[tuple[str, Path]]],
    base_rows_for_mode: Mapping[str, Mapping[str, Any]],
    ablate_rows_for_mode: Mapping[str, Sequence[Mapping[str, Any]]],
    split: str,
    mode: str,
    snapshot: str | None = None,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
    include_fold_models: bool = False,
) -> dict[str, Any]:
    """Run full Test B protocol evaluation for one measurement mode ('strict' or 'exported')."""
    all_db_builds = list(scout_db.builds.values())
    if snapshot is not None:
        selected_snaps = {snapshot}
    else:
        matched_snaps = {
            b["snapshot"]
            for b in all_db_builds
            if (b["id"] in base_rows_for_mode or b["id"] in ablate_rows_for_mode) and b["snapshot"]
        }
        if PRIMARY_SNAPSHOT in matched_snaps and len(matched_snaps) > 1:
            selected_snaps = {PRIMARY_SNAPSHOT}
        else:
            selected_snaps = matched_snaps if matched_snaps else {b["snapshot"] for b in all_db_builds}

    eligible_ids: list[str] = []
    filtered_out: Counter[str] = Counter()
    unknown_reasons: Counter[str] = Counter()
    unknown_ids: list[str] = []

    dropped_ablate: Counter[str] = Counter()
    total_ablate_rows = 0
    valid_ablate_rows = 0
    kind_counts: Counter[str] = Counter()

    resolved_meta: dict[str, dict[str, Any]] = {}
    unique_ids_by_build: dict[str, frozenset[str]] = {}
    xml_cov_by_build: dict[str, XmlCovariates] = {}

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

        cmeta = corpus_meta.get((snap, bid))
        if cmeta is None and bid in corpus_entries_by_id:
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
        if brow.get("error"):
            unknown_reasons["base_error"] += 1
            unknown_ids.append(bid)
            continue
        dps = brow.get("dps")
        ehp = brow.get("ehp")
        phys = brow.get("phys_hit")
        ele = brow.get("ele_hit")
        if isinstance(ele, dict):
            vals = [v for v in ele.values() if is_valid_positive_number(v)]
            ele = min(vals) if vals else None
        if not is_valid_positive_number(dps):
            unknown_reasons["invalid_dps"] += 1
            unknown_ids.append(bid)
            continue
        if not (is_valid_positive_number(ehp) and is_valid_positive_number(phys) and is_valid_positive_number(ele)):
            unknown_reasons["invalid_survival"] += 1
            unknown_ids.append(bid)
            continue

        main_skill = str(brow.get("skill") or b["main_skill"] or "").strip()
        if not main_skill or scorer.resolve_seed(main_skill) is None:
            unknown_reasons["unresolved_main_skill"] += 1
            unknown_ids.append(bid)
            continue

        xml_path = cmeta.get("_xml_path") if cmeta is not None else None
        if xml_path is None and bid in corpus_entries_by_id:
            for cs, xp in corpus_entries_by_id[bid]:
                if xp.is_file() and (cs == snap or not selected_snaps):
                    xml_path = xp
                    break
        xml_cov = XmlCovariates()
        if xml_path is not None and Path(xml_path).is_file():
            try:
                xml_cov = parse_build_xml(Path(xml_path).read_text(encoding="utf-8"), main_skill_name=main_skill)
            except ET.ParseError:
                xml_cov = XmlCovariates()

        resolved_meta[bid] = {
            "id": bid,
            "snapshot": snap,
            "class_name": str(b["class"] or ""),
            "ascendancy": asc,
            "main_skill": main_skill,
        }
        unique_ids_by_build[bid] = xml_cov.equipped_unique_ids
        xml_cov_by_build[bid] = xml_cov

    unmatched_ablate = sum(1 for bid in ablate_rows_for_mode if bid not in scout_db.builds)

    # Near-duplicate clustering (>= 3 shared equipped item Unique IDs count as one)
    rep_ids, clusters, _ = cluster_near_duplicates(
        list(resolved_meta.keys()),
        unique_ids_by_build,
        min_shared_uids=3,
    )

    # Assemble ablated pieces for clustered representative builds
    build_ablations: list[BuildAblations] = []
    builds_without_pairs = 0

    for bid in rep_ids:
        meta = resolved_meta[bid]
        rows = ablate_rows_for_mode.get(bid, ())
        if not rows:
            builds_without_pairs += 1
            continue

        raw_pieces: list[tuple[str, str, float, float]] = []
        for row in rows:
            total_ablate_rows += 1
            loss, err = compute_ablation_loss(row)
            if loss is None:
                dropped_ablate[err or "unknown"] += 1
                continue
            uid = str(row.get("uid") or "").strip()
            if not uid:
                dropped_ablate["missing_uid"] += 1
                continue
            ent = scorer.resolve_piece(uid)
            # The main skill is what pieces link to, not a piece: removing it is always total loss.
            seed = scorer.resolve_seed(meta["main_skill"])
            if ent is not None and seed is not None and ent["name"] == seed["name"]:
                dropped_ablate["main_skill_itself"] += 1
                continue
            kind = normalize_ablate_kind(
                row.get("kind"),
                uid,
                entity=ent,
                xml_cov=xml_cov_by_build.get(bid),
                row=row,
            )
            link_sc = scorer.score(meta["main_skill"], uid)
            raw_pieces.append((uid, kind, loss, link_sc))
            valid_ablate_rows += 1
            kind_counts[kind] += 1

        if len(raw_pieces) < 2:
            builds_without_pairs += 1
            continue

        losses = [x[2] for x in raw_pieces]
        if len(set(losses)) < 2:
            builds_without_pairs += 1
            continue

        ranks = percentile_ranks(losses)
        pieces = [
            AblatedPiece(
                build_id=bid,
                uid=uid,
                kind=kind,
                loss=loss,
                loss_rank=rk,
                link_score=lsc,
            )
            for (uid, kind, loss, lsc), rk in zip(raw_pieces, ranks)
        ]
        build_ablations.append(BuildAblations(
            id=bid,
            snapshot=meta["snapshot"],
            class_name=meta["class_name"],
            ascendancy=meta["ascendancy"],
            main_skill=meta["main_skill"],
            pieces=pieces,
        ))

    loco = _run_loco_test_b(build_ablations, lambdas=lambdas)

    class_deltas = [v["delta"] for _, v in sorted(loco["class_results"].items())]
    n_eval_classes = len(class_deltas)
    pos_classes = sum(1 for d in class_deltas if d > 0.0)

    # Evaluate the 3 frozen protocol conditions for Test B
    conditions: dict[str, dict[str, Any]] = {}

    # Condition 1: AUC >= 0.60
    if loco["auc_full"] is None or n_eval_classes == 0 or loco["n_pairs"] == 0:
        conditions["auc_ge_0.60"] = {"status": "FAIL (insufficient)", "pass": False, "value": None, "threshold": 0.60}
    else:
        ok = loco["auc_full"] >= 0.60
        conditions["auc_ge_0.60"] = {"status": "PASS" if ok else "FAIL", "pass": ok, "value": loco["auc_full"], "threshold": 0.60}

    # Condition 2: >= 0.05 above kind-only
    if loco["delta"] is None or n_eval_classes == 0 or loco["n_pairs"] == 0:
        conditions["delta_ge_0.05"] = {"status": "FAIL (insufficient)", "pass": False, "value": None, "threshold": 0.05}
    else:
        ok = loco["delta"] >= 0.05
        conditions["delta_ge_0.05"] = {"status": "PASS" if ok else "FAIL", "pass": ok, "value": loco["delta"], "threshold": 0.05}

    # Condition 3: positive in >= 9 of 10 classes
    req_pos = required_positive_classes(n_eval_classes, 9, 10)
    if n_eval_classes < req_pos:
        conditions["positive_classes_ge_9_of_10"] = {
            "status": "FAIL (insufficient)",
            "pass": False,
            "value": pos_classes,
            "n_classes": n_eval_classes,
            "required": req_pos,
        }
    else:
        ok = pos_classes >= req_pos
        conditions["positive_classes_ge_9_of_10"] = {
            "status": "PASS" if ok else "FAIL",
            "pass": ok,
            "value": pos_classes,
            "n_classes": n_eval_classes,
            "required": req_pos,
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
            "builds_resolved": len(resolved_meta),
            "builds_unknown": len(unknown_ids),
            "unknown_reasons": dict(sorted(unknown_reasons.items())),
            "unmatched_ablate_builds": unmatched_ablate,
            "filtered_out": dict(sorted(filtered_out.items())),
            "clusters": len(clusters),
            "duplicate_clusters_merged": len(resolved_meta) - len(clusters),
            "builds_used": loco["n_builds_used"],
            "builds_without_pairs": builds_without_pairs,
            "classes": n_eval_classes,
            "ascendancies": loco["n_ascendancies"],
            "pairs": loco["n_pairs"],
            "ablate_rows_total": total_ablate_rows,
            "ablate_rows_valid": valid_ablate_rows,
            "ablate_rows_dropped": sum(dropped_ablate.values()),
            "dropped_reasons": dict(sorted(dropped_ablate.items())),
            "piece_kinds": dict(sorted(kind_counts.items())),
        },
        "metrics": {
            "auc_kind_only": loco["auc_kind"],
            "auc_full": loco["auc_full"],
            "auc_raw_link": loco["auc_raw_link"],
            "delta": loco["delta"],
            "positive_classes": pos_classes,
        },
        "conditions": conditions,
        "class_results": loco["class_results"],
        "ascendancy_results": loco["ascendancy_results"],
        "unknown_build_ids": sorted(unknown_ids),
    }
    if include_fold_models:
        result["fold_models"] = loco["fold_models"]
    return result


def run_test_b(
    db_path: Path,
    base_path: Path,
    ablate_path: Path,
    split: str = "dev",
    corpus_dir: Path | None = None,
    snapshot: str | None = None,
    include_fold_models: bool = False,
) -> dict[str, Any]:
    """Top-level entry point for Test B inside builds."""
    scout_db = load_scout_db(db_path)
    scorer = LinkScorer(scout_db.entities, facts_by_uid=scout_db.facts_by_uid)

    corpus_meta: dict[tuple[str, str], dict[str, Any]] = {}
    corpus_entries: dict[str, list[tuple[str, Path]]] = {}
    if corpus_dir is not None and corpus_dir.is_dir():
        corpus_meta, corpus_entries = load_corpus_index(corpus_dir)

    base_by_mode: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in load_jsonl(base_path):
        bid = row.get("id")
        if not bid:
            continue
        m = str(row.get("mode") or "strict").strip().lower()
        base_by_mode[m][str(bid)] = row

    ablate_by_mode: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for row in load_jsonl(ablate_path):
        bid = row.get("id")
        if not bid:
            continue
        m = str(row.get("mode") or "strict").strip().lower()
        ablate_by_mode[m][str(bid)].append(row)

    strict_res = evaluate_test_b_mode(
        scout_db=scout_db,
        scorer=scorer,
        corpus_meta=corpus_meta,
        corpus_entries_by_id=corpus_entries,
        base_rows_for_mode=base_by_mode.get("strict", {}),
        ablate_rows_for_mode=ablate_by_mode.get("strict", {}),
        split=split,
        mode="strict",
        snapshot=snapshot,
        include_fold_models=include_fold_models,
    )

    sensitivity: dict[str, Any] = {}
    if "exported" in base_by_mode or "exported" in ablate_by_mode:
        sensitivity["exported"] = evaluate_test_b_mode(
            scout_db=scout_db,
            scorer=scorer,
            corpus_meta=corpus_meta,
            corpus_entries_by_id=corpus_entries,
            base_rows_for_mode=base_by_mode.get("exported", {}),
            ablate_rows_for_mode=ablate_by_mode.get("exported", {}),
            split=split,
            mode="exported",
            snapshot=snapshot,
            include_fold_models=include_fold_models,
        )

    return {
        "test": "B",
        "protocol_version": "v1",
        "split": split,
        "verdict": strict_res["verdict"],
        "pass": strict_res["pass"],
        "main": strict_res,
        "sensitivity": sensitivity,
    }
