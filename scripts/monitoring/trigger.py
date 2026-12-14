"""Trigger Airflow on a new object version or a monitoring alert."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def trigger(base, key, version, reason):
    url = urlsplit(base)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost")):
        raise ValueError("Airflow API requires HTTPS or a local port-forward")
    identity = hashlib.sha256(f"{reason}:{key}:{version}".encode()).hexdigest()[:24]
    payload = json.dumps(
        {
            "dag_run_id": f"{reason}-{identity}",
            "conf": {"trigger": reason, "data_key": key, "version_id": version},
        }
    ).encode()
    credentials = f'{os.environ["AIRFLOW_API_USER"]}:{os.environ["AIRFLOW_API_PASSWORD"]}'
    auth = base64.b64encode(credentials.encode()).decode()
    request = Request(
        base.rstrip("/") + "/api/v1/dags/credit_model_retraining/dagRuns",
        data=payload,
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)["dag_run_id"]
    except HTTPError as error:
        if error.code == 409:
            return f"{reason}-{identity}"
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_key")
    parser.add_argument("version_id")
    parser.add_argument("--reason", choices=["data", "drift"], default="data")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--url", default=os.environ.get("AIRFLOW_API_URL", "http://127.0.0.1:8080"))
    args = parser.parse_args()
    if not args.data_key.startswith("incoming/") or not args.data_key.endswith(".csv"):
        parser.error("data_key must be a CSV object under incoming/")
    if args.report:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        supervised = report.get("supervised", {})
        if not (
            report["data_drift"] or supervised.get("performance_decay") or supervised.get("possible_concept_drift")
        ):
            print("No monitoring trigger")
            return
    print(trigger(args.url, args.data_key, args.version_id, args.reason))


if __name__ == "__main__":
    main()
