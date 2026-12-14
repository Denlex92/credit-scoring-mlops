"""Exercise the project's S3 backend with temporary localhost storage and terraform_data."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import boto3
from moto.server import ThreadedMotoServer


def main():
    terraform = shutil.which(os.getenv("TF_BIN", "terraform"))
    if not terraform:
        raise RuntimeError("Terraform executable not found")
    versions = (Path(__file__).resolve().parents[1] / "versions.tf").read_text(encoding="utf-8")
    backend = re.search(r'(?ms)^  backend "s3" \{.*?^  \}', versions).group()
    bucket = "credit-lab-state"
    key = "credit-scoring/terraform.tfstate"
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    try:
        _, port = server.get_host_and_port()
        endpoint = f"http://127.0.0.1:{port}"
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id="testing",
            aws_secret_access_key="testing",
            region_name="us-east-1",
        )
        client.create_bucket(Bucket=bucket)
        client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        backend = backend.replace("https://storage.yandexcloud.net", endpoint)
        assert endpoint in backend and "yandexcloud.net" not in backend
        settings = f'    bucket = "{bucket}"\n    key = "{key}"\n    use_path_style = true'
        backend = backend.replace('backend "s3" {', 'backend "s3" {\n' + settings)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "TF_", "YC_"))}
        env.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", CHECKPOINT_DISABLE="1")
        if terraform.endswith(".exe") and os.name == "posix":
            env["WSLENV"] = "AWS_ACCESS_KEY_ID:AWS_SECRET_ACCESS_KEY:CHECKPOINT_DISABLE"
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as d:
            root = Path(d)
            fixture = "terraform {\n" + backend + '\n}\nresource "terraform_data" "probe" { input = "credit-lab" }\n'
            (root / "main.tf").write_text(fixture, encoding="utf-8")

            def run(*args):
                return subprocess.check_output([terraform, *args], cwd=root, env=env, text=True, timeout=60)

            run("init", "-input=false", "-no-color")
            run("apply", "-input=false", "-auto-approve", "-no-color")
            obj = client.get_object(Bucket=bucket, Key=key)
            stored = json.loads(obj["Body"].read())
            pulled = json.loads(run("state", "pull"))
            assert stored["lineage"] == pulled["lineage"]
            value = pulled["resources"][0]["instances"][0]["attributes"]["input"]
            assert (value["value"] if isinstance(value, dict) else value) == "credit-lab"
            assert obj.get("VersionId")
            assert not (root / "terraform.tfstate").exists()
            print(
                json.dumps(
                    {
                        "backend": "S3 / local Moto",
                        "key": key,
                        "versioned": bool(obj.get("VersionId")),
                        "write": True,
                        "readback": True,
                        "local_state": False,
                        "cloud_resources_created": 0,
                    },
                    indent=2,
                )
            )
    finally:
        server.stop()


if __name__ == "__main__":
    main()
