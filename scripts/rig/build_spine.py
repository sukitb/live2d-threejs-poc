# Build a Spine 4.2 skeleton (JSON + atlas + one texture page) from a See-through layer export
# (layers.json + PNGs, as written by scripts/seethrough/export_layers.py or serverless_run.py).
#
# The rig is generic for a front-facing standing character: rigid region attachments on a small
# bone tree, physics on hair and earrings, and one looping `idle` animation (breathing, head sway,
# blink). Pivots are estimated from the layer bounding boxes.
#
#   uv run --no-project --with pillow python scripts/rig/build_spine.py LAYERS_DIR OUT_DIR ID
# writes OUT_DIR/ID.json, OUT_DIR/ID.atlas, OUT_DIR/ID.png (load in the viewer as `ID`).
import argparse
import json
import math
import os

from PIL import Image

SPINE_VERSION = "4.2.43"  # any 4.2.x; the runtime only checks major.minor
PAGE_W, PAD = 2048, 2

# layer name (prefix) -> bone; first match wins, unmatched layers go to "hips"
SLOT_BONE = [
    ("back hair", "hair_back"), ("front hair", "hair_front"), ("earwear", "earrings"),
    ("eyewhite-l", "eye_l"), ("irides-l", "eye_l"), ("eyelash-l", "eye_l"),
    ("eyewhite-r", "eye_r"), ("irides-r", "eye_r"), ("eyelash-r", "eye_r"),
    ("mouth", "mouth"), ("face", "head"), ("nose", "head"), ("ears", "head"),
    ("eyebrow", "head"), ("headwear", "head"), ("eyewear", "head"),
    ("neckwear", "neck"), ("neck", "neck"), ("handwear-l", "arm_l"), ("handwear-r", "arm_r"),
    ("topwear", "torso"), ("tail", "hips"), ("wings", "torso"),
]


def bone_for(name: str) -> str:
    return next((b for p, b in SLOT_BONE if name.startswith(p)), "hips")


class Box:
    """Layer bounds in source-image pixels (y down)."""

    def __init__(self, layers, *names):
        ls = [l for l in layers if any(l["name"].startswith(n) for n in names)]
        if not ls:
            raise SystemExit(f"rig needs a layer named {names}")
        self.x0 = min(l["x"] for l in ls)
        self.y0 = min(l["y"] for l in ls)
        self.x1 = max(l["x"] + l["w"] * l["scale"] for l in ls)
        self.y1 = max(l["y"] + l["h"] * l["scale"] for l in ls)
        self.cx, self.cy = (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2
        self.w, self.h = self.x1 - self.x0, self.y1 - self.y0


def pack(layers, src_dir):
    """Shelf-pack every layer PNG into one page; returns page image and region rects."""
    order = sorted(layers, key=lambda l: -l["h"])
    rects, x, y, shelf = {}, PAD, PAD, 0
    for l in order:
        if x + l["w"] + PAD > PAGE_W:
            x, y, shelf = PAD, y + shelf + PAD, 0
        rects[l["name"]] = (x, y)
        x += l["w"] + PAD
        shelf = max(shelf, l["h"])
    height = 1 << math.ceil(math.log2(y + shelf + PAD))
    if height > 4096:
        raise SystemExit(f"layers need a {PAGE_W}x{height} page; split pages not implemented")
    page = Image.new("RGBA", (PAGE_W, height))
    for l in layers:
        page.paste(Image.open(os.path.join(src_dir, l["file"])).convert("RGBA"), rects[l["name"]])
    return page, rects


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("layers_dir")
    ap.add_argument("out_dir")
    ap.add_argument("id")
    a = ap.parse_args()

    layers = json.load(open(os.path.join(a.layers_dir, "layers.json")))["layers"]
    src_w = max(l["x"] + l["w"] * l["scale"] for l in layers)
    src_h = max(l["y"] + l["h"] * l["scale"] for l in layers)
    cx_img = sum(Box(layers, n).cx for n in ("face", "topwear")) / 2

    def spine(px, py):  # source px (y down) -> skeleton units (y up, origin between the feet)
        return px - cx_img, src_h - py

    # ---- bone pivots (world, skeleton units) and world rotations ----
    face, neck, top, bottom = (Box(layers, n) for n in ("face", "neck", "topwear", "bottomwear"))
    hair_f, hair_b = Box(layers, "front hair"), Box(layers, "back hair")
    eye_l, eye_r = Box(layers, "eyewhite-l", "irides-l", "eyelash-l"), Box(layers, "eyewhite-r", "irides-r", "eyelash-r")
    world = {  # name: (parent, (x, y), rotation, length)
        "root": (None, (0, 0), 0, 0),
        "hips": ("root", spine(bottom.cx, bottom.y0), 0, 0),
        "torso": ("hips", spine(top.cx, bottom.y0), 90, top.h),
        "neck": ("torso", spine(neck.cx, neck.y1 - neck.h * 0.25), 90, neck.h * 0.5),
        "head": ("neck", spine(face.cx, neck.y0 + neck.h * 0.35), 90, face.h),
        "hair_front": ("head", spine(hair_f.cx, hair_f.y0 + hair_f.h * 0.15), -90, hair_f.h * 0.85),
        "hair_back": ("head", spine(hair_b.cx, hair_b.y0 + hair_b.h * 0.15), -90, hair_b.h * 0.85),
        "eye_l": ("head", spine(eye_l.cx, eye_l.cy), 0, 0),
        "eye_r": ("head", spine(eye_r.cx, eye_r.cy), 0, 0),
        "mouth": ("head", spine(Box(layers, "mouth").cx, Box(layers, "mouth").cy), 0, 0),
    }
    if any(l["name"].startswith("earwear") for l in layers):
        ear = Box(layers, "earwear")
        world["earrings"] = ("head", spine(ear.cx, ear.y0), -90, ear.h)
    for side in ("l", "r"):
        if any(l["name"] == f"handwear-{side}" for l in layers):
            arm = Box(layers, f"handwear-{side}")
            inner = arm.x0 if arm.cx > top.cx else arm.x1  # shoulder: top edge, body side
            world[f"arm_{side}"] = ("torso", spine((inner + arm.cx) / 2, arm.y0 + arm.h * 0.05), -90, arm.h)

    bones = []
    for name, (parent, (wx, wy), rot, length) in world.items():
        b = {"name": name}
        if parent:
            _, (px, py), prot, _ = world[parent]
            r = math.radians(-prot)
            dx, dy = wx - px, wy - py
            b.update(parent=parent, x=round(dx * math.cos(r) - dy * math.sin(r), 2),
                     y=round(dx * math.sin(r) + dy * math.cos(r), 2), rotation=rot - prot)
        if length:
            b["length"] = round(length, 1)
        bones.append(b)

    # ---- slots, attachments, atlas ----
    os.makedirs(a.out_dir, exist_ok=True)
    page, rects = pack(layers, a.layers_dir)
    page.save(os.path.join(a.out_dir, f"{a.id}.png"), optimize=True)
    atlas = [f"{a.id}.png", f"size:{page.width},{page.height}", "filter:Linear,Linear", "pma:false"]
    slots, attachments = [], {}
    for l in layers:  # layers.json is bottom -> top, which is Spine draw order
        name, bone = os.path.splitext(l["file"])[0], bone_for(l["name"])
        rx, ry = rects[l["name"]]
        atlas += [name, f"bounds:{rx},{ry},{l['w']},{l['h']}"]
        _, (bx, by), brot, _ = world[bone]
        cx, cy = spine(l["x"] + l["w"] * l["scale"] / 2, l["y"] + l["h"] * l["scale"] / 2)
        r = math.radians(-brot)
        dx, dy = cx - bx, cy - by
        slots.append({"name": name, "bone": bone, "attachment": name})
        attachments[name] = {name: {
            "x": round(dx * math.cos(r) - dy * math.sin(r), 2), "y": round(dx * math.sin(r) + dy * math.cos(r), 2),
            "rotation": -brot, "scaleX": l["scale"], "scaleY": l["scale"], "width": l["w"], "height": l["h"]}}
    with open(os.path.join(a.out_dir, f"{a.id}.atlas"), "w") as f:
        f.write("\n".join(atlas) + "\n")

    # ---- physics: hair and earrings follow head motion ----
    physics = [
        {"name": "hair_front", "bone": "hair_front", "rotate": 1, "inertia": 0.5, "strength": 160, "damping": 0.85, "mass": 1.2},
        {"name": "hair_back", "bone": "hair_back", "rotate": 1, "inertia": 0.6, "strength": 120, "damping": 0.85, "mass": 1.5},
    ]
    if "earrings" in world:
        physics.append({"name": "earrings", "bone": "earrings", "rotate": 1, "inertia": 1, "strength": 60, "damping": 0.8, "mass": 1})

    # ---- idle animation (3 s loop) ----
    dur, n = 3.0, 24

    def wave(amp, phase=0.0, base=0.0):
        return [round(base + amp * math.sin(2 * math.pi * (i / n + phase)), 4) for i in range(n + 1)]

    def keys1(values):
        return [{"time": round(dur * i / n, 4), "value": v} for i, v in enumerate(values)]

    def keys2(xs, ys):
        return [{"time": round(dur * i / n, 4), "x": x, "y": y} for i, (x, y) in enumerate(zip(xs, ys))]

    ones = [1.0] * (n + 1)
    blink = [{"time": 0, "x": 1, "y": 1}, {"time": 1.9, "x": 1, "y": 1}, {"time": 1.96, "x": 1, "y": 0.1},
             {"time": 2.02, "x": 1, "y": 0.1}, {"time": 2.1, "x": 1, "y": 1}, {"time": dur, "x": 1, "y": 1}]
    idle = {"bones": {
        # torso bone points up, so its local x axis is vertical: scale x = chest rise
        "torso": {"scale": keys2(wave(0.008, 0, 1), ones)},
        "head": {"rotate": keys1(wave(1.2, 0.15)), "translate": keys2([0] * (n + 1), wave(1.5, 0.05))},
        "eye_l": {"scale": blink}, "eye_r": {"scale": blink},
    }}
    for side, sign in (("l", 1), ("r", -1)):
        if f"arm_{side}" in world:
            idle["bones"][f"arm_{side}"] = {"rotate": keys1(wave(0.6 * sign, 0.1))}

    skeleton = {
        "skeleton": {"spine": SPINE_VERSION, "x": -cx_img, "y": 0, "width": round(src_w), "height": round(src_h),
                     "images": "./", "audio": ""},
        "bones": bones,
        "slots": slots,
        "physics": physics,
        "skins": [{"name": "default", "attachments": attachments}],
        "animations": {"idle": idle},
    }
    with open(os.path.join(a.out_dir, f"{a.id}.json"), "w") as f:
        json.dump(skeleton, f, indent=1)
    print(f"{len(bones)} bones, {len(slots)} slots, page {page.width}x{page.height} -> {a.out_dir}/{a.id}.*")


if __name__ == "__main__":
    main()
