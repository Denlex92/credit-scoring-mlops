"""Compare current scoring data with a reference batch; optionally use observed outcomes."""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from evidently import Report
from evidently.presets import DataDriftPreset
from sklearn.metrics import brier_score_loss

from src.config import RAW_FEATURES, TARGET
from src.models.experiment import assign_variant
from src.models.metrics import compute_metrics
from src.models.onnx_inference import load_onnx_model

MIN_LABELED_ROWS = 200
MIN_PER_RISK_BIN = 30
RISK_BINS = np.array([0.0, 0.1, 0.2, 0.4, 0.6, 0.8, 1.0])


def read_batch(path):
    data = pd.read_csv(path)
    x = data[RAW_FEATURES].apply(pd.to_numeric, errors="raise")
    if x.empty or not np.isfinite(x.to_numpy()).all():
        raise ValueError(f"Expected non-empty finite features in {path}")
    return data, x


def calibration_shift(ref_y, ref_pred, cur_y, cur_pred):
    reference_bin = np.digitize(ref_pred, RISK_BINS[1:-1])
    current_bin = np.digitize(cur_pred, RISK_BINS[1:-1])
    results = []
    for index in range(len(RISK_BINS) - 1):
        ref_mask, cur_mask = reference_bin == index, current_bin == index
        n_ref, n_cur = int(ref_mask.sum()), int(cur_mask.sum())
        if min(n_ref, n_cur) < MIN_PER_RISK_BIN:
            continue
        ref_residual = ref_y[ref_mask] - ref_pred[ref_mask]
        cur_residual = cur_y[cur_mask] - cur_pred[cur_mask]
        shift = float(cur_residual.mean() - ref_residual.mean())
        stderr = np.sqrt(ref_residual.var(ddof=1) / n_ref + cur_residual.var(ddof=1) / n_cur)
        results.append(
            {
                "risk_bin": RISK_BINS[index : index + 2].tolist(),
                "reference_rows": n_ref,
                "current_rows": n_cur,
                "residual_shift": shift,
                "flag": bool(abs(shift) > max(0.08, 3 * stderr)),
            }
        )
    return results


def supervised(reference, current, reference_probability, current_probability, threshold):
    ref_labels = reference.get(TARGET)
    current_labels = current.get(TARGET)
    if ref_labels is None or current_labels is None:
        return {"status": "waiting_for_outcomes"}
    for labels in (ref_labels, current_labels):
        if not labels.dropna().isin([0, 1]).all():
            raise ValueError("Observed outcomes must be 0, 1 or missing")
    ref_mask, cur_mask = ref_labels.notna(), current_labels.notna()
    ref_y, cur_y = ref_labels[ref_mask].to_numpy(), current_labels[cur_mask].to_numpy()
    if min(len(ref_y), len(cur_y)) < MIN_LABELED_ROWS or set(ref_y) != {0, 1} or set(cur_y) != {0, 1}:
        return {"status": "insufficient_labeled_rows", "current_labeled_rows": len(cur_y)}
    ref_p, cur_p = reference_probability[ref_mask], current_probability[cur_mask]
    ref_metrics, cur_metrics = compute_metrics(ref_y, ref_p, threshold), compute_metrics(cur_y, cur_p, threshold)
    ref_brier = float(brier_score_loss(ref_y, ref_p))
    cur_brier = float(brier_score_loss(cur_y, cur_p))
    bins = calibration_shift(ref_y, ref_p, cur_y, cur_p)
    return {
        "status": "evaluated",
        "current_labeled_rows": len(cur_y),
        "reference": {**ref_metrics, "brier": ref_brier},
        "current": {**cur_metrics, "brier": cur_brier},
        "performance_decay": ref_metrics["roc_auc"] - cur_metrics["roc_auc"] > 0.03 or cur_brier - ref_brier > 0.02,
        "possible_concept_drift": any(row["flag"] for row in bins),
        "calibration_bins": bins,
    }


def evaluate_ab(current, frame, control_probability, treatment, threshold, experiment):
    if TARGET not in current or "subject_id" not in current:
        return {"status": "requires_labeled_subject_ids"}
    eligible = current[TARGET].isin([0, 1]) & current["subject_id"].notna()
    experiment_key = os.getenv("SCORING_EXPERIMENT_KEY", "")
    percent = int(os.getenv("TREATMENT_PERCENT", "50"))
    cohort = np.array([assign_variant(str(key), experiment, percent, experiment_key) for key in current["subject_id"]])
    # Match the serving batch size even with dynamic INT8 activation scales.
    treatment_probability = np.zeros(len(frame))
    for index in np.flatnonzero(cohort == "treatment"):
        treatment_probability[index] = treatment.predict_proba(frame.iloc[[index]])[0, 1]
    summary = {"status": "offline_replay", "experiment": experiment}
    for variant, probability in (("control", control_probability), ("treatment", treatment_probability)):
        mask = eligible & (cohort == variant)
        labels = current.loc[mask, TARGET]
        summary[variant] = {"rows": int(mask.sum())}
        if len(labels) >= MIN_LABELED_ROWS and set(labels) == {0, 1}:
            summary[variant]["metrics"] = compute_metrics(labels, probability[mask], threshold)
    return summary


def observed_ab(current, threshold):
    required = {TARGET, "served_variant", "served_probability"}
    if not required.issubset(current.columns):
        return None
    eligible = current.dropna(subset=list(required))
    if not eligible["served_variant"].isin(["control", "treatment"]).all():
        raise ValueError("Unknown served variant in observed A/B outcomes")
    if not eligible["served_probability"].between(0, 1).all() or not eligible[TARGET].isin([0, 1]).all():
        raise ValueError("Invalid probability or outcome in observed A/B outcomes")
    summary = {"status": "observed_outcomes"}
    for variant, rows in eligible.groupby("served_variant"):
        labels = rows[TARGET]
        summary[variant] = {"rows": len(rows)}
        if len(rows) >= MIN_LABELED_ROWS and set(labels) == {0, 1}:
            summary[variant]["metrics"] = compute_metrics(labels, rows["served_probability"], threshold)
    return summary


def run(reference_path, current_path, model_path, meta_path, output, candidate=None, experiment="credit-onnx-v1"):
    reference, ref_x = read_batch(reference_path)
    current, cur_x = read_batch(current_path)
    model, meta = load_onnx_model(str(model_path), str(meta_path))
    threshold = float(meta["threshold"])
    reference_probability = model.predict_proba(ref_x)[:, 1]
    current_probability = model.predict_proba(cur_x)[:, 1]
    report = Report([DataDriftPreset(drift_share=0.3)])
    snapshot = report.run(current_data=cur_x, reference_data=ref_x)
    raw = snapshot.dict()
    metric = next(metric for metric in raw["metrics"] if metric["metric_id"].startswith("DriftedColumnsCount"))
    drift_share = float(metric["value"]["share"])
    output.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(output / "data_drift.html"))
    result = {
        "reference_rows": len(reference),
        "current_rows": len(current),
        "data_drift_share": drift_share,
        "data_drift": drift_share >= 0.3,
        "supervised": supervised(reference, current, reference_probability, current_probability, threshold),
    }
    observed = observed_ab(current, threshold)
    if observed is not None:
        result["ab_observed"] = observed
    if candidate:
        treatment, _ = load_onnx_model(str(candidate), str(meta_path))
        result["ab"] = evaluate_ab(current, cur_x, current_probability, treatment, threshold, experiment)
    (output / "drift_summary.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--model", type=Path, default=Path("models/neural/credit_mlp.onnx"))
    parser.add_argument("--metadata", type=Path, default=Path("models/neural/model_meta.json"))
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--out", type=Path, default=Path("reports/production-drift"))
    args = parser.parse_args()
    run(args.reference, args.current, args.model, args.metadata, args.out, args.candidate)


if __name__ == "__main__":
    main()
