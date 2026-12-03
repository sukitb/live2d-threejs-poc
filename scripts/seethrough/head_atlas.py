# Pack the small head layers of an export (see export_layers.py) into one RGB atlas so a
# single upscaler call (e.g. Topaz via ElevenLabs) covers them all, then unpack the result.
#
# Upscalers drop alpha, so: RGB is edge-bled into the transparent area before upscaling
# (no background colour leaks into edges) and alpha is resized separately with Lanczos.
#
#   pack:   uv run --no-project --with pillow --with numpy --with scipy python \
#             scripts/seethrough/head_atlas.py pack EXPORT_DIR WORK_DIR
#   unpack: ... head_atlas.py unpack EXPORT_DIR WORK_DIR UPSCALED.png OUT_DIR
import argparse
import json
import os
import shutil

import numpy as np
from PIL import Image
from scipy import ndimage

HEAD = {
    "back hair", "front hair", "face", "neck", "headwear", "earwear", "ears-l", "ears-r",
    "mouth", "nose", "eyebrow-l", "eyebrow-r", "eyewhite-l", "eyewhite-r",
    "irides-l", "irides-r", "eyelash-l", "eyelash-r",
}
PAD = 24
ATLAS_W = 760


def bleed(rgba: np.ndarray) -> np.ndarray:
    solid = rgba[..., 3] > 8
    if solid.all() or not solid.any():
        return rgba[..., :3]
    iy, ix = ndimage.distance_transform_edt(~solid, return_distances=False, return_indices=True)
    return rgba[..., :3][iy, ix]


def pack(export_dir: str, work: str):
    layers = json.load(open(os.path.join(export_dir, "layers.json")))["layers"]
    items = sorted((l for l in layers if l["name"] in HEAD), key=lambda l: -l["h"])
    pos, x, y, shelf = {}, PAD, PAD, 0
    for l in items:  # shelf packing, tallest first
        if x + l["w"] + PAD > ATLAS_W:
            x, y, shelf = PAD, y + shelf + PAD, 0
        pos[l["name"]] = (x, y)
        x += l["w"] + PAD
        shelf = max(shelf, l["h"])
    h = y + shelf + PAD
    rgb = np.full((h, ATLAS_W, 3), 128, np.uint8)
    alpha = np.zeros((h, ATLAS_W), np.uint8)
    half = PAD // 2
    for l in items:
        tile = np.array(Image.open(os.path.join(export_dir, l["file"])).convert("RGBA"))
        px, py = pos[l["name"]]
        ext = np.zeros((l["h"] + PAD, l["w"] + PAD, 4), np.uint8)
        ext[half:half + l["h"], half:half + l["w"]] = tile
        rgb[py - half:py + l["h"] + half, px - half:px + l["w"] + half] = bleed(ext)
        alpha[py:py + l["h"], px:px + l["w"]] = tile[..., 3]
    os.makedirs(work, exist_ok=True)
    Image.fromarray(rgb).save(os.path.join(work, "head_atlas_rgb.png"))
    Image.fromarray(alpha).save(os.path.join(work, "head_atlas_alpha.png"))
    json.dump({"size": [ATLAS_W, h], "pos": pos}, open(os.path.join(work, "head_atlas.json"), "w"), indent=1)
    print(f"atlas {ATLAS_W}x{h}, {len(items)} layers -> {work}/head_atlas_rgb.png")


def unpack(export_dir: str, work: str, upscaled: str, out: str):
    meta = json.load(open(os.path.join(export_dir, "layers.json")))
    atlas = json.load(open(os.path.join(work, "head_atlas.json")))
    rgb = Image.open(upscaled).convert("RGB")
    k = rgb.width / atlas["size"][0]
    if abs(rgb.height / atlas["size"][1] - k) > 1e-3 or k != int(k):
        raise SystemExit(f"upscaled atlas {rgb.size} is not an integer multiple of {atlas['size']}")
    k = int(k)
    rgb = np.array(rgb)
    alpha = np.array(Image.open(os.path.join(work, "head_atlas_alpha.png")).resize((rgb.shape[1], rgb.shape[0]), Image.LANCZOS))
    os.makedirs(out, exist_ok=True)
    for l in meta["layers"]:
        if l["name"] in atlas["pos"]:
            px, py = atlas["pos"][l["name"]]
            sy, sx = slice(py * k, (py + l["h"]) * k), slice(px * k, (px + l["w"]) * k)
            Image.fromarray(np.dstack([rgb[sy, sx], alpha[sy, sx]]), "RGBA").save(os.path.join(out, l["file"]))
            l.update(w=l["w"] * k, h=l["h"] * k, scale=round(l["scale"] / k, 6), upscaled=k)
        else:
            shutil.copy(os.path.join(export_dir, l["file"]), os.path.join(out, l["file"]))
    json.dump(meta, open(os.path.join(out, "layers.json"), "w"), indent=1)
    print(f"unpacked x{k} -> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pack", "unpack"])
    ap.add_argument("export_dir")
    ap.add_argument("work")
    ap.add_argument("upscaled", nargs="?")
    ap.add_argument("out", nargs="?")
    a = ap.parse_args()
    if a.cmd == "pack":
        pack(a.export_dir, a.work)
    else:
        unpack(a.export_dir, a.work, a.upscaled, a.out)
