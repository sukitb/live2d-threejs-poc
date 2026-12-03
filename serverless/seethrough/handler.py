# RunPod Serverless worker: See-through layer decomposition.
#
# input:  {"image_b64": <PNG/JPEG bytes, base64>, "resolution": 2048, "seed": 42, "tblr_split": true}
# output: {"layers": [...layers.json entries...], "zip_b64": <PNGs + layers.json, base64>,
#          "seconds": {...}, "cold": bool}
# The layered PSD itself (~20 MB at 2048) would exceed RunPod's 10 MB /run payload limit, so the
# worker returns the exported layers (~2 MB zipped), the same format scripts/seethrough/export_layers.py writes.
import base64
import io
import os
import shutil
import sys
import tempfile
import time
import zipfile

LAYERDIFF_REPO = "layerdifforg/seethroughv0.0.2_layerdiff3d"
MARIGOLD_REPO = "24yearsold/seethroughv0.0.1_marigold"
RUNPOD_CACHE = "/runpod-volume/huggingface-cache/hub"  # endpoint "Model" = LAYERDIFF_REPO

os.chdir("/see-through")  # its code resolves assets relative to the repo root
import runpod  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402
from PIL import Image  # noqa: E402
from utils.inference_utils import apply_layerdiff, apply_marigold, further_extr  # noqa: E402
from utils.torch_utils import seed_everything  # noqa: E402

sys.path.insert(0, "/app")
from export_layers import export  # noqa: E402


def layerdiff_source() -> str:
    """Snapshot dir from Runpod's model cache (host-local, download not billed); falls back to the
    repo id, which diffusers then downloads during the (billed) cold start."""
    snaps = os.path.join(RUNPOD_CACHE, "models--" + LAYERDIFF_REPO.replace("/", "--"), "snapshots")
    found = sorted(os.listdir(snaps)) if os.path.isdir(snaps) else []
    return os.path.join(snaps, found[0]) if found else LAYERDIFF_REPO


# The public image ships no weights, and an endpoint can cache only one model: the ~3 GB depth
# model downloads here, once per worker cold start.
LAYERDIFF = layerdiff_source()
MARIGOLD = snapshot_download(MARIGOLD_REPO, local_dir="/models/marigold")
print(f"layerdiff: {LAYERDIFF}\nmarigold: {MARIGOLD}", flush=True)

_warm = False


def handler(job):
    global _warm
    inp = job["input"]
    resolution = int(inp.get("resolution", 2048))
    seed = int(inp.get("seed", 42))
    tblr_split = bool(inp.get("tblr_split", True))
    if resolution % 64:
        return {"error": f"resolution must be a multiple of 64, got {resolution}"}

    cold, _warm = not _warm, True
    t = {}
    work = tempfile.mkdtemp(prefix="st_")
    try:
        img = Image.open(io.BytesIO(base64.b64decode(inp["image_b64"])))
        src = os.path.join(work, "input.png")
        img.save(src)
        save_dir = os.path.join(work, "out")

        seed_everything(seed)
        s = time.time()
        apply_layerdiff(src, LAYERDIFF, save_dir=save_dir, seed=seed, resolution=resolution,
                        disable_progressbar=True)
        t["layerdiff"] = round(time.time() - s, 1)
        s = time.time()
        apply_marigold(src, MARIGOLD, save_dir=save_dir, seed=seed, disable_progressbar=True)
        t["marigold"] = round(time.time() - s, 1)
        s = time.time()
        further_extr(os.path.join(save_dir, "input"), rotate=False, save_to_psd=True, tblr_split=tblr_split)
        t["psd"] = round(time.time() - s, 1)

        layers_dir = os.path.join(work, "layers")
        meta = export(os.path.join(save_dir, "input.psd"), layers_dir, img.size)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name in os.listdir(layers_dir):
                z.write(os.path.join(layers_dir, name), name)
        return {
            "layers": meta["layers"],
            "zip_b64": base64.b64encode(buf.getvalue()).decode(),
            "seconds": t,
            "cold": cold,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


runpod.serverless.start({"handler": handler})
