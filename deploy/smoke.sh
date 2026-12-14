#!/usr/bin/env bash
set -euo pipefail
base="${1:?expected base URL}"
curl -fsS --max-time 5 --retry 10 --retry-delay 2 --retry-all-errors --retry-max-time 35 "$base/" >/dev/null
curl -fsS --max-time 15 --retry 3 --retry-delay 2 \
  -H 'content-type: application/json' --data-binary @scripts/sample_request.json "$base/predict" |
  python3 -c 'import json,sys; p=json.load(sys.stdin); assert 0<=p["default_probability"]<=1; print(p["model_name"], p["default_probability"])'
