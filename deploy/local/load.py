"""Run against the loopback lab cluster only. Uses its self-signed TLS certificates."""

import collections
import concurrent.futures
import http.client
import json
import os
import socket
import ssl
import subprocess
import time
from pathlib import Path

lab = Path(os.environ["CREDIT_LAB"])
ip = subprocess.check_output(
    ["docker", "inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", "creditpj-k3s"], text=True
).strip()
body = Path("scripts/sample_request.json").read_bytes()


def connect(env):
    name = env + ".credit.test"
    context = ssl.create_default_context(cafile=str(lab / (env + ".crt")))
    connection = http.client.HTTPSConnection(name, 30443, context=context, timeout=8)
    connection.sock = context.wrap_socket(socket.create_connection((ip, 30443), timeout=8), server_hostname=name)
    return connection


def predict(connection, subject):
    headers = {"Content-Type": "application/json", "X-Experiment-Subject": subject}
    connection.request("POST", "/predict", body, headers)
    response = connection.getresponse()
    score = json.loads(response.read())
    assert response.status == 200 and 0 <= score["default_probability"] <= 1
    return response.getheader("X-Model-Variant")


def worker(index, until):
    client = connect("production")
    times = []
    errors = 0
    try:
        while time.monotonic() < until:
            start = time.monotonic()
            try:
                assert predict(client, f"local-{index}") == "control"
                times.append(1000 * (time.monotonic() - start))
            except Exception:
                errors += 1
                client.close()
                time.sleep(0.1)
                client = connect("production")
    finally:
        client.close()
    return times, errors


if __name__ == "__main__":
    stage = connect("staging")
    arms = [predict(stage, f"sample-{n}") for n in range(120)]
    assert arms == [predict(stage, f"sample-{n}") for n in range(120)]
    assert set(arms) == {"control", "treatment"}
    stage.close()
    clients = int(os.getenv("LAB_CLIENTS", "6"))
    assert 1 <= clients <= 32
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(clients) as pool:
        results = list(pool.map(lambda i: worker(i, start + 85), range(clients)))
    elapsed = time.monotonic() - start
    values = sorted(t for block, _ in results for t in block)
    print(
        json.dumps(
            {
                "protocol": "HTTPS via Traefik -> Nginx -> FastAPI",
                "staging_subjects": dict(collections.Counter(arms)),
                "sticky_on_replay": True,
                "production_clients": clients,
                "elapsed_seconds": round(elapsed, 2),
                "valid": len(values),
                "errors": sum(errors for _, errors in results),
                "valid_per_second": round(len(values) / elapsed, 2),
                "p95_ms": round(values[int(0.95 * len(values))], 2),
            },
            indent=2,
        )
    )
