#!/usr/bin/env bash
# Isolated test of the real DAG with a disposable S3-compatible service on loopback.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 EVIDENTLY_DISABLE_TELEMETRY=1
export AIRFLOW_HOME="$(mktemp -d)" AIRFLOW__CORE__DAGS_FOLDER="$PWD/deploy/airflow/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False
export AWS_ACCESS_KEY_ID=testing AWS_SECRET_ACCESS_KEY=testing AWS_DEFAULT_REGION=us-east-1
port=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
export SCORING_BUCKET=credit-lab S3_ENDPOINT_URL="http://127.0.0.1:$port"
moto_server -H 127.0.0.1 -p "$port" > "$AIRFLOW_HOME/moto.log" 2>&1 &
moto_pid=$!
trap 'kill "$moto_pid" 2>/dev/null || true' EXIT
airflow db migrate > "$AIRFLOW_HOME/migrate.log" 2>&1
kill -0 "$moto_pid"
python - <<'PY'
import os
import numpy as np
from tests.conftest import make_credit_df
from src.config import RAW_FEATURES, TARGET
from scripts.model_training.retrain import s3_client
s = s3_client()
bucket = os.environ["SCORING_BUCKET"]
s.create_bucket(Bucket=bucket)
s.put_bucket_versioning(Bucket=bucket,VersioningConfiguration={"Status":"Enabled"})
df = make_credit_df(900, seed=715)[RAW_FEATURES+[TARGET]].copy()
df[TARGET] = np.random.default_rng(42).binomial(1,0.44,len(df))
for key, data in [("latest",df),("pending",df.drop(columns=TARGET))]:
    s.put_object(Bucket=bucket,Key=f"incoming/{key}.csv",Body=data.to_csv(index=False).encode())
PY
DAG=credit_model_retraining
airflow dags test "$DAG" 2026-02-01 --conf '{"trigger":"drift","data_key":"incoming/pending.csv"}' > "$AIRFLOW_HOME/pending.log" 2>&1
airflow dags test "$DAG" 2026-02-02 --conf '{"trigger":"data","data_key":"incoming/latest.csv"}' > "$AIRFLOW_HOME/data.log" 2>&1
airflow dags test "$DAG" 2026-02-03 > "$AIRFLOW_HOME/scheduled.log" 2>&1
python - <<'PY'
import json, os
from scripts.model_training.retrain import s3_client, run_s3
s = s3_client()
b = os.environ["SCORING_BUCKET"]
keys = [v["Key"] for v in s.list_objects_v2(Bucket=b)["Contents"]]
decisions = {}
for k in keys:
    if k.endswith("/decision.json"):
        d = json.loads(s.get_object(Bucket=b, Key=k)["Body"].read())
        decisions[k.split("/")[-2]] = d
        assert d["s3_source_version"]
        if d["status"] == "candidate_ready":
            for name in ("credit_mlp.onnx","credit_mlp_int8.onnx","model_meta.json","validation.json"):
                assert d["candidate_prefix"]+"/"+name in keys
assert decisions["drift"]["status"] == "waiting_for_new_labels"
assert decisions["schedule"]["status"] == decisions["data"]["status"] == "candidate_ready"
assert run_s3("incoming/latest.csv","data") == decisions["data"]
print(json.dumps({"mode":"airflow dags test + local Moto S3","objects":len(keys),
                  "idempotent":True,"decisions":decisions},indent=2))
PY
