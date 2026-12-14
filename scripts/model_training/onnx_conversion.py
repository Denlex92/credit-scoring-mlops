"""Train, validate and benchmark deployment artifacts. Run as a module from the repo root."""

import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
from time import perf_counter_ns

import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process
from sklearn.model_selection import train_test_split
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from src.config import RAW_FEATURES, TARGET
from src.models.metrics import best_f1_threshold, compute_metrics
from src.models.neural import CreditMLP, CreditProbability

INPUT = "features"
OUTPUT = "probability"
WEIGHTS = "credit_mlp.pt"
ONNX = "credit_mlp.onnx"
INT8 = "credit_mlp_int8.onnx"
METADATA = "model_meta.json"
SEED = 42


def read_split(path):
    data = pd.read_csv(path)
    values = data[RAW_FEATURES].to_numpy(dtype=np.float32)
    labels = data[TARGET].to_numpy(dtype=np.float32)
    if not np.isfinite(values).all() or set(labels) != {0.0, 1.0}:
        raise ValueError(f"Expected finite features and both binary target classes in {path}")
    return values, labels


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def train(features, labels, epochs):
    torch.manual_seed(SEED)
    train_x, valid_x, train_y, valid_y = train_test_split(
        features, labels, random_state=SEED, test_size=0.2, stratify=labels
    )
    tensors = TensorDataset(torch.from_numpy(train_x), torch.from_numpy(train_y))
    loader = DataLoader(tensors, batch_size=256, shuffle=True)
    model = CreditMLP()
    model.fit_normalizer(tensors.tensors[0])
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.001)
    loss_fn = nn.BCEWithLogitsLoss()
    best_loss = float("inf")
    best_state = None
    valid_x, valid_targets = torch.from_numpy(valid_x), torch.from_numpy(valid_y)
    for epoch in range(epochs):
        model.train()
        for batch, target in loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(batch), target)
            loss.backward()
            optimizer.step()
        model.eval()
        with torch.inference_mode():
            val_loss = loss_fn(model(valid_x), valid_targets).item()
        if val_loss < best_loss:
            best_loss = val_loss
            best_state = {name: value.clone() for name, value in model.state_dict().items()}
            best_epoch = epoch + 1
    model.load_state_dict(best_state)
    with torch.inference_mode():
        threshold = best_f1_threshold(valid_y, CreditProbability(model)(valid_x).numpy())
    return model, threshold, best_epoch


def export(model_dir, train_path, epochs):
    features, labels = read_split(train_path)
    model, threshold, best_epoch = train(features, labels, epochs)
    model_dir.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), model_dir / WEIGHTS)
    torch.onnx.export(
        CreditProbability(model).eval(),
        (torch.from_numpy(features[:2]),),
        str(model_dir / ONNX),
        input_names=[INPUT],
        output_names=[OUTPUT],
        dynamic_axes={INPUT: {0: "batch"}, OUTPUT: {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    with_preprocessing = model_dir / "quantization_input.onnx"
    try:
        quant_pre_process(model_dir / ONNX, with_preprocessing, skip_optimization=True)
        quantize_dynamic(with_preprocessing, model_dir / INT8, weight_type=QuantType.QInt8)
    finally:
        with_preprocessing.unlink(missing_ok=True)
    write_json(
        model_dir / METADATA,
        {
            "model_name": "credit_mlp",
            "threshold": threshold,
            "features": RAW_FEATURES,
            "input": INPUT,
            "output": OUTPUT,
            "train_rows": len(labels),
            "train_sha256": hashlib.sha256(train_path.read_bytes()).hexdigest(),
            "seed": SEED,
            "selected_epoch": best_epoch,
        },
    )


def load_torch(model_dir, device="cpu"):
    model = CreditMLP()
    model.load_state_dict(torch.load(model_dir / WEIGHTS, map_location="cpu", weights_only=True))
    return CreditProbability(model).eval().to(device)


def session(path, threads):
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = threads
    settings.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=settings, providers=["CPUExecutionProvider"])


def onnx_predict(runtime, features):
    return runtime.run([OUTPUT], {INPUT: features})[0]


def validate(model_dir, test_path, threads):
    features, labels = read_split(test_path)
    meta = json.loads((model_dir / METADATA).read_text(encoding="utf-8"))
    threshold = meta["threshold"]
    full = model_dir / ONNX
    quantized = model_dir / INT8
    for artifact in (full, quantized):
        onnx.checker.check_model(str(artifact))
    operations = {node.op_type for node in onnx.load(quantized).graph.node}
    if "MatMulInteger" not in operations:
        raise RuntimeError("INT8 model contains no quantized matrix multiplications")
    with torch.inference_mode():
        original = load_torch(model_dir)(torch.from_numpy(features)).numpy()
    runtime = session(full, threads)
    fp32 = onnx_predict(runtime, features)
    np.testing.assert_allclose(fp32, original, atol=1e-6, rtol=1e-5)
    np.testing.assert_allclose(onnx_predict(runtime, features[:1]), original[:1], atol=1e-6, rtol=1e-5)
    # Exercise legacy category codes accepted by the API as well as the cleaned CSV.
    legacy = features[:3].copy()
    legacy[:, 2], legacy[:, 3] = [0, 5, 6], 0
    canonical = legacy.copy()
    canonical[:, 2], canonical[:, 3] = 4, 3
    np.testing.assert_array_equal(onnx_predict(runtime, legacy), onnx_predict(runtime, canonical))
    quantized_session = session(quantized, threads)
    int8 = onnx_predict(quantized_session, features)
    # Dynamic activation ranges depend on the batch. The live API scores a single row.
    single = np.concatenate([onnx_predict(quantized_session, row[None, :]) for row in features])
    if not np.isfinite(single).all() or not ((single >= 0.0) & (single <= 1.0)).all():
        raise ValueError("Invalid single-row INT8 probability")
    if not np.isfinite(int8).all() or not ((int8 >= 0.0) & (int8 <= 1.0)).all():
        raise ValueError("Invalid probability in INT8 output")
    scores = {
        "pytorch": compute_metrics(labels, original, threshold),
        "onnx_fp32": compute_metrics(labels, fp32, threshold),
        "onnx_int8": compute_metrics(labels, int8, threshold),
        "onnx_int8_single": compute_metrics(labels, single, threshold),
    }
    if any(scores["pytorch"]["roc_auc"] - scores[k]["roc_auc"] > 0.01 for k in ("onnx_int8", "onnx_int8_single")):
        raise ValueError("INT8 ROC-AUC loss exceeds 0.01")
    if quantized.stat().st_size >= full.stat().st_size:
        raise ValueError("INT8 artifact is not smaller than FP32")
    return {
        "test_rows": len(labels),
        "test_sha256": hashlib.sha256(test_path.read_bytes()).hexdigest(),
        "threshold": threshold,
        "scores": scores,
        "max_abs_error": {
            "onnx_fp32": float(np.max(np.abs(fp32 - original))),
            "onnx_int8": float(np.max(np.abs(int8 - original))),
        },
        "single_class_disagreements": int(np.count_nonzero((single >= threshold) != (original >= threshold))),
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (model_dir / WEIGHTS, full, quantized)},
        "int8_class_disagreements": int(np.count_nonzero((int8 >= threshold) != (original >= threshold))),
        "artifact_bytes": {p.name: p.stat().st_size for p in (model_dir / WEIGHTS, full, quantized)},
    }


def timed(predict, batch_size, repeats):
    for _ in range(30):
        predict()
    samples = []
    started = perf_counter_ns()
    for _ in range(repeats):
        before = perf_counter_ns()
        predict()
        samples.append((perf_counter_ns() - before) / 1_000_000)
    elapsed_s = (perf_counter_ns() - started) / 1_000_000_000
    return {
        "p50_ms": float(np.median(samples)),
        "p95_ms": float(np.percentile(samples, 95)),
        "rows_per_sec": batch_size * repeats / elapsed_s,
    }


def benchmark(model_dir, test_path, threads, repeats, device):
    features, _ = read_split(test_path)
    cpu = load_torch(model_dir)
    fp32 = session(model_dir / ONNX, threads)
    int8 = session(model_dir / INT8, threads)
    use_gpu = device != "cpu" and torch.cuda.is_available()
    if device == "cuda" and not use_gpu:
        raise RuntimeError("CUDA requested but is not available in this PyTorch installation")
    gpu = load_torch(model_dir, "cuda") if use_gpu else None
    rows = []
    with torch.inference_mode():
        for batch_size in (1, 32, 256, 1024):
            values = features[:batch_size].copy()
            tensor = torch.from_numpy(values)
            runners = {
                "pytorch_cpu": lambda: cpu(tensor),
                "onnx_fp32_cpu": lambda: onnx_predict(fp32, values),
                "onnx_int8_cpu": lambda: onnx_predict(int8, values),
            }
            if gpu is not None:
                # Include host-to-device and device-to-host copies, as for a CPU-side API.
                runners["pytorch_cuda"] = lambda: gpu(tensor.to("cuda")).cpu()
            for name, predict in runners.items():
                rows.append({"backend": name, "batch_size": batch_size, **timed(predict, batch_size, repeats)})
    return {
        "platform": platform.platform(),
        "cpu": os.getenv("PROCESSOR_IDENTIFIER") or platform.processor() or platform.machine(),
        "logical_cpus": os.cpu_count(),
        "gpu": torch.cuda.get_device_name() if use_gpu else None,
        "torch": torch.__version__,
        "onnxruntime": ort.__version__,
        "threads": threads,
        "repeats": repeats,
        "warmup": 30,
        "results": rows,
    }


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["export", "validate", "benchmark", "all"])
    parser.add_argument("--data", type=Path, default=Path("data/processed"))
    parser.add_argument("--artifacts", type=Path, default=Path("models/neural"))
    parser.add_argument("--report", type=Path, default=Path("reports/onnx"))
    parser.add_argument("--threads", type=positive_int, default=1)
    parser.add_argument("--epochs", type=positive_int, default=45)
    parser.add_argument("--repeats", type=positive_int, default=500)
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    if args.command in ("export", "all"):
        export(args.artifacts, args.data / "train.csv", args.epochs)
    if args.command in ("validate", "all"):
        write_json(args.report / "validation.json", validate(args.artifacts, args.data / "test.csv", args.threads))
    if args.command in ("benchmark", "all"):
        results = benchmark(args.artifacts, args.data / "test.csv", args.threads, args.repeats, args.device)
        write_json(args.report / "benchmark.json", results)


if __name__ == "__main__":
    main()
