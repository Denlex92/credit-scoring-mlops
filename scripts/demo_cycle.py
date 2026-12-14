"""Exercise monitoring, delayed labels, A/B replay and retraining using synthetic events."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from scripts.model_training.retrain import run_pipeline
from scripts.monitoring.drift_report import run
from src.config import RAW_FEATURES, TARGET
from tests.conftest import make_credit_df


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("reports/cycle"))
    args = parser.parse_args()
    base = Path("data/processed")
    ref = base / "test.csv"
    control = Path("models/neural")
    model = control / "credit_mlp.onnx"
    meta = control / "model_meta.json"
    os.environ.update(TREATMENT_PERCENT="20", SCORING_EXPERIMENT_KEY="local-simulation-only")
    with TemporaryDirectory() as folder:
        batch = Path(folder) / "current.csv"
        replay = pd.read_csv(ref)
        replay["subject_id"] = [f"demo-{i}" for i in range(len(replay))]
        replay.to_csv(batch, index=False)
        baseline = run(ref, batch, model, meta, args.out / "baseline", control / "credit_mlp_int8.onnx")
        if baseline["data_drift"] or baseline["supervised"]["performance_decay"]:
            raise RuntimeError("Reference self-comparison failed")
        synthetic = make_credit_df(n=900, seed=715)[RAW_FEATURES + [TARGET]].copy()
        # A controlled change in the conditional outcome distribution for a failure drill.
        synthetic[TARGET] = np.random.default_rng(42).binomial(1, 0.44, len(synthetic))
        synthetic.drop(columns=TARGET).to_csv(batch, index=False)
        cfg = argparse.Namespace(
            current=batch, data=base, control=control, output=args.out, epochs=45, threads=1, trigger="drift"
        )
        waiting = run_pipeline(cfg)
        if waiting["status"] != "waiting_for_new_labels":
            raise RuntimeError(waiting)
        synthetic.to_csv(batch, index=False)
        labeled = run_pipeline(cfg)
        if labeled["status"] not in {"candidate_ready", "candidate_rejected"}:
            raise RuntimeError(labeled)
        result = {"scenario": "synthetic_shift", "before_labels": waiting, "after_labels": labeled}
        (args.out / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
