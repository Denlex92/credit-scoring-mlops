"""Train a candidate from a new batch and optionally publish its artifacts to S3."""

import argparse
import hashlib
import json
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from scripts.model_training.onnx_conversion import INT8, METADATA, ONNX, export, validate
from scripts.monitoring.drift_report import MIN_LABELED_ROWS, read_batch, run
from src.config import RAW_FEATURES, ROOT, TARGET


def new_training_rows(base_path, test_path, current):
    if TARGET not in current:
        return current.iloc[:0]
    features = [*RAW_FEATURES, TARGET]
    labeled = current.loc[current[TARGET].isin([0, 1]), features].drop_duplicates()
    seen = pd.concat([pd.read_csv(base_path), pd.read_csv(test_path)])[features]
    # Include the untouched benchmark only for exclusion. Do not train on its rows.
    seen_x = pd.MultiIndex.from_frame(seen[RAW_FEATURES])
    return labeled.loc[~pd.MultiIndex.from_frame(labeled[RAW_FEATURES]).isin(seen_x)]


def run_pipeline(config):
    import torch

    torch.set_num_threads(config.threads)
    output = config.output
    output.mkdir(parents=True, exist_ok=True)
    base, test = config.data / "train.csv", config.data / "test.csv"
    control, metadata = config.control / ONNX, config.control / METADATA
    current_frame, _ = read_batch(config.current)
    digest = hashlib.sha256(config.current.read_bytes()).hexdigest()
    model_digest = hashlib.sha256(control.read_bytes() + metadata.read_bytes()).hexdigest()
    training_digest = hashlib.sha256(base.read_bytes() + test.read_bytes()).hexdigest()
    run_id = hashlib.sha256(f"{digest}:{model_digest}:{training_digest}".encode()).hexdigest()[:32]
    work = output / run_id
    work.mkdir(exist_ok=True)
    decision_path = work / "decision.json"
    drift = run(test, config.current, control, metadata, work / "monitor")
    candidates = new_training_rows(base, test, current_frame)
    supervised = drift["supervised"]
    reasons = [
        name
        for name, present in {
            "new_labeled_data": config.trigger == "data",
            "scheduled_check": config.trigger == "schedule",
            "data_drift": drift["data_drift"],
            "performance_decay": supervised.get("performance_decay", False),
            "possible_concept_drift": supervised.get("possible_concept_drift", False),
        }.items()
        if present
    ]
    decision = {"run_id": run_id, "batch_sha256": digest, "new_labeled_rows": len(candidates), "triggers": reasons}
    if not reasons or len(candidates) < MIN_LABELED_ROWS:
        decision["status"] = "waiting_for_new_labels" if reasons else "no_trigger"
    else:
        package = work / "candidate"
        with TemporaryDirectory(prefix="train-", dir=work) as temporary:
            merged = Path(temporary) / "train.csv"
            pd.concat([pd.read_csv(base), candidates], ignore_index=True).to_csv(merged, index=False)
            export(package, merged, config.epochs)
        checks = validate(package, test, config.threads)
        baseline = supervised.get("reference")
        if baseline is None:
            # The control is scored on the same fixed test split even when current labels are incomplete.
            reference_only = run(test, test, control, metadata, work / "control_check")
            baseline = reference_only["supervised"]["reference"]
        candidate_auc = checks["scores"]["onnx_fp32"]["roc_auc"]
        decision.update(
            status="candidate_ready" if candidate_auc >= baseline["roc_auc"] - 0.01 else "candidate_rejected",
            baseline_roc_auc=baseline["roc_auc"],
            candidate_roc_auc=candidate_auc,
        )
        (work / "validation.json").write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    decision_path.write_text(json.dumps(decision, indent=2) + "\n", encoding="utf-8")
    return decision


def s3_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT_URL", "https://storage.yandexcloud.net"),
        region_name=os.getenv("AWS_DEFAULT_REGION", "ru-central1"),
    )


def run_s3(data_key, trigger="schedule", version_id=None):
    """Process a private S3 object. Publish the decision after all preceding uploads succeed."""
    from botocore.exceptions import ClientError

    if not data_key.startswith("incoming/") or not data_key.endswith(".csv"):
        raise ValueError("data_key must point to a CSV under incoming/")
    bucket = os.environ["SCORING_BUCKET"]
    client = s3_client()
    with TemporaryDirectory(prefix="credit-retrain-") as folder:
        root = Path(folder)
        current = root / "current.csv"
        try:
            current_info = client.get_object(
                Bucket=bucket, Key=data_key, **({"VersionId": version_id} if version_id else {})
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"} and trigger == "schedule":
                return {"status": "waiting_for_input"}
            raise
        with closing(current_info["Body"]) as source, current.open("wb") as stream:
            for chunk in source.iter_chunks():
                stream.write(chunk)
        config = argparse.Namespace(
            current=current,
            output=root / "output",
            data=ROOT / "data/processed",
            control=ROOT / "models/neural",
            threads=1,
            epochs=45,
            trigger=trigger,
        )
        identity = hashlib.sha256(
            current.read_bytes()
            + (config.control / ONNX).read_bytes()
            + (config.control / METADATA).read_bytes()
            + (config.data / "train.csv").read_bytes()
            + (config.data / "test.csv").read_bytes()
        ).hexdigest()[:32]
        decision_key = f"runs/{identity}/{trigger}/decision.json"
        try:
            result = client.get_object(Bucket=bucket, Key=decision_key)
            with closing(result["Body"]) as body:
                return json.loads(body.read())
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
                raise
        decision = run_pipeline(config)
        work = config.output / decision["run_id"]
        decision["s3_source_version"] = current_info.get("VersionId")
        prefix = f"runs/{identity}/{trigger}"
        for name in ("data_drift.html", "drift_summary.json"):
            client.upload_file(str(work / "monitor" / name), bucket, f"{prefix}/monitor/{name}")
        if decision["status"] == "candidate_ready":
            candidate_prefix = f"candidates/{identity}"
            for name in (ONNX, INT8, METADATA):
                client.upload_file(str(work / "candidate" / name), bucket, f"{candidate_prefix}/{name}")
            client.upload_file(str(work / "validation.json"), bucket, f"{candidate_prefix}/validation.json")
            decision["candidate_prefix"] = candidate_prefix
        client.put_object(
            Bucket=bucket, Key=decision_key, Body=json.dumps(decision).encode(), ContentType="application/json"
        )
        return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reports/retraining"))
    parser.add_argument("--data", type=Path, default=Path("data/processed"))
    parser.add_argument("--control", type=Path, default=Path("models/neural"))
    parser.add_argument("--trigger", choices=["data", "schedule", "drift"], default="data")
    parser.add_argument("--epochs", type=int, default=45)
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()
    if min(args.epochs, args.threads) < 1:
        parser.error("--epochs and --threads must be positive")
    print(json.dumps(run_pipeline(args), indent=2))


if __name__ == "__main__":
    main()
