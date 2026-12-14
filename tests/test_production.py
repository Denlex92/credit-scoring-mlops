"""Tests for deployment artifacts. Install requirements-cycle.txt for the full suite."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config import TARGET
from src.models.experiment import assign_variant

pytest.importorskip("onnxruntime")
pytest.importorskip("evidently")
pytest.importorskip("torch")
pytest.importorskip("onnx")

from fastapi.testclient import TestClient  # noqa: E402

from scripts.model_training.retrain import new_training_rows, run_s3  # noqa: E402
from scripts.monitoring.drift_report import observed_ab, supervised  # noqa: E402
from scripts.monitoring.trigger import trigger  # noqa: E402
from src.api import app as api  # noqa: E402

DATA = Path("data/processed")
MODELS = Path("models/neural")


def test_sticky_experiment():
    subjects = [f"subject-{i}" for i in range(1000)]
    result = [assign_variant(s, "demo", 20, "test") for s in subjects]
    assert 140 < result.count("treatment") < 260
    assert result == [assign_variant(s, "demo", 20, "test") for s in subjects]
    assert assign_variant(None, "demo", 100, "test") == "control"


def test_api_serves_both_variants(monkeypatch):
    monkeypatch.setattr(api, "MODEL_PATH", str(MODELS / "credit_mlp.onnx"))
    monkeypatch.setattr(api, "TREATMENT_MODEL", str(MODELS / "credit_mlp_int8.onnx"))
    for name in ("META_PATH", "TREATMENT_METADATA"):
        monkeypatch.setattr(api, name, str(MODELS / "model_meta.json"))
    monkeypatch.setattr(api, "TREATMENT_PERCENT", 100)
    monkeypatch.setattr(api, "EXPERIMENT_KEY", "local-test")
    client = TestClient(api.app)
    assert client.get("/health").status_code == 200
    payload = json.loads(Path("scripts/sample_request.json").read_text())
    for arm, headers in [("control", {}), ("treatment", {"X-Experiment-Subject": "abc"})]:
        response = client.post("/predict", json=payload, headers=headers)
        assert response.status_code == 200
        assert response.headers["X-Model-Variant"] == arm
        assert 0 < response.json()["default_probability"] < 1
        assert f'credit_model_predictions_total{{variant="{arm}"}}' in client.get("/metrics").text
    assert client.post("/predict", json=dict(payload, AGE=10)).status_code == 422


def test_retraining_excludes_known_rows():
    train, test = DATA / "train.csv", DATA / "test.csv"
    same = pd.concat([pd.read_csv(p).head(3) for p in (train, test)])
    same[TARGET] = 1 - same[TARGET]
    assert new_training_rows(train, test, same).empty
    fresh = same.iloc[[0]].copy()
    fresh["LIMIT_BAL"] = 1234567
    assert len(new_training_rows(train, test, pd.concat([fresh, fresh]))) == 1


def test_no_labels_and_invalid_labels():
    df = pd.DataFrame({TARGET: [0, 1]})
    p = np.array([0.1, 0.9])
    assert supervised(df, pd.DataFrame(), p, p, 0.5)["status"] == "waiting_for_outcomes"
    assert supervised(df, df, p, p, 0.5)["status"] == "insufficient_labeled_rows"
    with pytest.raises(ValueError):
        supervised(df, pd.DataFrame({TARGET: [1, 2]}), p, p, 0.5)


def test_deterioration_and_conditional_shift():
    p = np.repeat([0.15, 0.7], 500)
    y = np.r_[np.zeros(425), np.ones(75), np.zeros(150), np.ones(350)]
    ref, cur = pd.DataFrame({TARGET: y}), pd.DataFrame({TARGET: 1 - y})
    assert not supervised(ref, ref, p, p, 0.5)["performance_decay"]
    report = supervised(ref, cur, p, p, 0.5)
    assert report["performance_decay"] and report["possible_concept_drift"]


def test_observed_experiment_rejects_bad_probabilities():
    with pytest.raises(ValueError):
        observed_ab(pd.DataFrame({TARGET: [1], "served_variant": ["control"], "served_probability": [1.1]}), 0.5)


def test_trigger_rejects_invalid_endpoints():
    with pytest.raises(ValueError):
        trigger("http://insecure.example", "incoming/one.csv", "v1", "data")
    with pytest.raises(ValueError):
        run_s3("candidates/invalid.csv")
