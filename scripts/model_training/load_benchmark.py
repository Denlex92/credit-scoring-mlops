"""Benchmark the HTTP frontend or API with concurrent requests and persistent connections."""

import argparse
import http.client
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import numpy as np


def worker(target, body, repetitions):
    connection_type = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(target.hostname, target.port, timeout=10)
    path = target.path.rstrip("/") + "/predict"
    latencies = []
    try:
        for _ in range(repetitions):
            started = perf_counter()
            connection.request("POST", path, body=body, headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            payload = response.read()
            latencies.append((perf_counter() - started) * 1000)
            if response.status != 200 or not 0 <= json.loads(payload)["default_probability"] <= 1:
                raise RuntimeError(f"Scoring request failed with status {response.status}")
    finally:
        connection.close()
    return latencies


def benchmark(url, body, users, repetitions):
    target = urlsplit(url)
    if target.scheme not in ("http", "https") or not target.hostname:
        raise ValueError("Expected an HTTP(S) endpoint")
    worker(target, body, 20)
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        requests = [pool.submit(worker, target, body, repetitions) for _ in range(users)]
        samples = [duration for task in requests for duration in task.result()]
    elapsed = perf_counter() - started
    return {
        "concurrency": users,
        "requests": len(samples),
        "request_per_sec": len(samples) / elapsed,
        "p50_ms": float(np.percentile(samples, 50)),
        "p95_ms": float(np.percentile(samples, 95)),
        "p99_ms": float(np.percentile(samples, 99)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--repetitions", type=int, default=150)
    parser.add_argument("--sample", type=Path, default=Path("scripts/sample_request.json"))
    parser.add_argument("--output", type=Path, default=Path("reports/onnx/http_load.json"))
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    body = args.sample.read_bytes()
    results = [benchmark(args.url, body, users, args.repetitions) for users in (1, 4, 16)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
