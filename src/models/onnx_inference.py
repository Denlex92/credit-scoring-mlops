"""Load and cache a CPU ONNX model using the existing predictor interface."""

import json
from functools import lru_cache

import numpy as np

from src.config import RAW_FEATURES, resolve


class OnnxPredictor:
    def __init__(self, session):
        self.session = session

    def predict_proba(self, frame):
        features = frame[RAW_FEATURES].to_numpy(dtype=np.float32)
        probability = self.session.run(["probability"], {"features": features})[0]
        return np.column_stack((1 - probability, probability))


@lru_cache(maxsize=8)
def load_onnx_model(model_path, meta_path):
    import onnxruntime as ort

    model = resolve(model_path)
    weights = model.read_bytes()
    meta = json.loads(resolve(meta_path).read_text(encoding="utf-8"))
    if meta["features"] != RAW_FEATURES or meta["input"] != "features" or meta["output"] != "probability":
        raise ValueError("ONNX metadata does not match the credit scoring API schema")
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 1
    settings.inter_op_num_threads = 1
    session = ort.InferenceSession(weights, sess_options=settings, providers=["CPUExecutionProvider"])
    return OnnxPredictor(session), meta
