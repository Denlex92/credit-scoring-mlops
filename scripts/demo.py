"""Local scoring UI and FastAPI using the packaged artifacts, bound to loopback only."""

import os
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]


def main():
    os.environ.setdefault("MODEL_PATH", "models/neural/credit_mlp.onnx")
    os.environ.setdefault("META_PATH", "models/neural/model_meta.json")
    from src.api.app import app

    app.mount("/demo", StaticFiles(directory=ROOT / "frontend", html=True), name="demo")
    print("Откройте http://127.0.0.1:8000/demo/")
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
