# Run See-through on the RunPod Serverless endpoint (serverless/seethrough) and unpack the layers
# into OUT_DIR in the same format as export_layers.py (PNGs + layers.json).
#
# Reads RUNPOD_API_KEY and RUNPOD_SEETHROUGH_ENDPOINT from the environment or from .credential
# (KEY=VALUE lines, gitignored).
#   uv run --no-project python scripts/seethrough/serverless_run.py IMAGE OUT_DIR [--resolution 2048]
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.request
import zipfile

API = "https://api.runpod.ai/v2"


def credentials() -> dict:
    env = {}
    path = os.path.join(os.path.dirname(__file__), "..", "..", ".credential")
    if os.path.exists(path):
        for line in open(path):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    env.update({k: v for k, v in os.environ.items() if k.startswith("RUNPOD_")})
    missing = [k for k in ("RUNPOD_API_KEY", "RUNPOD_SEETHROUGH_ENDPOINT") if not env.get(k)]
    if missing:
        sys.exit(f"missing {', '.join(missing)} (env or .credential)")
    return env


def call(method: str, url: str, key: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(url, method=method, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(req, data, timeout=60) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--resolution", type=int, default=2048)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-tblr-split", action="store_true")
    args = ap.parse_args()

    env = credentials()
    key, base = env["RUNPOD_API_KEY"], f"{API}/{env['RUNPOD_SEETHROUGH_ENDPOINT']}"
    image_b64 = base64.b64encode(open(args.image, "rb").read()).decode()
    if len(image_b64) > 9_500_000:
        sys.exit("image too large for the 10 MB /run payload; downscale it first")

    job = call("POST", f"{base}/run", key, {"input": {
        "image_b64": image_b64, "resolution": args.resolution, "seed": args.seed,
        "tblr_split": not args.no_tblr_split}})
    job_id, start = job["id"], time.time()
    print(f"job {job_id} queued")
    status = None
    while True:
        time.sleep(5)
        res = call("GET", f"{base}/status/{job_id}", key)
        if res["status"] != status:
            status = res["status"]
            print(f"[{time.time() - start:5.0f}s] {status}")
        if status in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"):
            break
    out = res.get("output") or {}
    if status != "COMPLETED" or "error" in out:
        sys.exit(f"job {status}: {out.get('error') or res.get('error')}")

    os.makedirs(args.out, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(base64.b64decode(out["zip_b64"]))).extractall(args.out)
    billed = (res.get("delayTime", 0) + res.get("executionTime", 0)) / 1000
    print(f"{len(out['layers'])} layers -> {args.out}  "
          f"(cold={out['cold']}, stages={out['seconds']}, queue+exec≈{billed:.0f}s)")


if __name__ == "__main__":
    main()
