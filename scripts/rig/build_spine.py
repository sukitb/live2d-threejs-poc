# Build a Spine 4.2 skeleton (JSON + atlas + one texture page) from a See-through layer export
# (layers.json + PNGs, as written by scripts/seethrough/export_layers.py or serverless_run.py).
#
# Generic rig for a front-facing standing character:
# - rigid region attachments on a small bone tree for most layers;
# - front/back hair as weighted meshes on left/right 3-bone chains with physics, so strands bend
#   instead of the whole hair swinging as one plate;
# - topwear as a weighted mesh with two chest bones (physics) found from the bright bust area;
# - one looping `idle` animation: breathing, head sway, blink, and a gentle wind on the hair.
#
#   uv run --no-project --with pillow --with numpy python scripts/rig/build_spine.py LAYERS_DIR OUT_DIR ID
# writes OUT_DIR/ID.json, OUT_DIR/ID.atlas, OUT_DIR/ID.png (load in the viewer as `ID`).
import argparse
import json
import math
import os

import numpy as np
from PIL import Image

SPINE_VERSION = "4.2.43"  # any 4.2.x; the runtime only checks major.minor
PAGE_W, PAD = 2048, 2
MESH_CELL = 24  # mesh grid spacing in layer pixels

# layer name (prefix) -> bone of its slot; first match wins, unmatched layers go to "hips"
SLOT_BONE = [
    ("back hair", "head"), ("front hair", "head"), ("earwear", "earrings"),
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


class Bones:
    """Setup-pose bones given in world space (skeleton units, degrees); emits parent-local JSON."""

    def __init__(self):
        self.world = {}  # name -> (parent, x, y, rotation, length)

    def add(self, name, parent, pos, rotation=0.0, length=0.0):
        self.world[name] = (parent, pos[0], pos[1], rotation, length)

    def __contains__(self, name):
        return name in self.world

    def to_local(self, bone, x, y):
        """World point -> bone-local point (setup pose; bones carry no scale)."""
        _, bx, by, rot, _ = self.world[bone]
        r = math.radians(-rot)
        dx, dy = x - bx, y - by
        return dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)

    def json(self):
        out = []
        for name, (parent, x, y, rot, length) in self.world.items():
            b = {"name": name}
            if parent:
                lx, ly = self.to_local(parent, x, y)
                b.update(parent=parent, x=round(lx, 2), y=round(ly, 2), rotation=round(rot - self.world[parent][3], 3))
            if length:
                b["length"] = round(length, 1)
            out.append(b)
        return out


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


def weighted_mesh(layer, alpha, bones, weights_at, to_spine):
    """Grid mesh over the layer's opaque cells; each vertex skinned by weights_at(source_x, source_y)."""
    w, h, s = layer["w"], layer["h"], layer["scale"]
    nx, ny = max(1, math.ceil(w / MESH_CELL)), max(1, math.ceil(h / MESH_CELL))
    gx = [round(i * w / nx) for i in range(nx + 1)]
    gy = [round(j * h / ny) for j in range(ny + 1)]
    index, uvs, vertices, triangles = {}, [], [], []

    def vertex(i, j):
        if (i, j) not in index:
            index[(i, j)] = len(index)
            uvs.extend([gx[i] / w, gy[j] / h])
            sx, sy = layer["x"] + gx[i] * s, layer["y"] + gy[j] * s
            x, y = to_spine(sx, sy)
            influences = [(b, wt) for b, wt in weights_at(sx, sy).items() if wt > 0.01]
            total = sum(wt for _, wt in influences)
            vertices.append(len(influences))
            for b, wt in influences:
                lx, ly = bones.to_local(b, x, y)
                vertices.extend([list(bones.world).index(b), round(lx, 2), round(ly, 2), round(wt / total, 4)])
        return index[(i, j)]

    for j in range(ny):
        for i in range(nx):
            cell = alpha[max(0, gy[j] - 1):gy[j + 1] + 1, max(0, gx[i] - 1):gx[i + 1] + 1]
            if cell.size and cell.max() > 8:
                a, b, c, d = vertex(i, j), vertex(i + 1, j), vertex(i + 1, j + 1), vertex(i, j + 1)
                triangles += [a, b, c, a, c, d]
    return {"type": "mesh", "uvs": [round(v, 5) for v in uvs], "triangles": triangles,
            "vertices": vertices, "hull": 0, "width": w, "height": h}


def find_bust(layer, alpha, rgb, midline_x):
    """Centers/radii (source px) of the two bright bust areas in the topwear layer, or None.
    Looks for light pixels in the 25–50 % height band, split at the body midline."""
    h, w = alpha.shape
    lum = rgb.mean(-1)
    mask = (lum > 185) & (alpha > 200)
    mask[: int(0.25 * h)] = False
    mask[int(0.5 * h):] = False
    mid = (midline_x - layer["x"]) / layer["scale"]
    mask[:, : max(0, int(mid - 0.32 * w))] = False
    mask[:, int(mid + 0.32 * w):] = False
    out = []
    for side in (np.arange(w) < mid, np.arange(w) >= mid):
        ys, xs = np.nonzero(mask & side[None, :])
        if len(xs) < 0.005 * w * h:
            return None
        s = layer["scale"]
        out.append((layer["x"] + xs.mean() * s, layer["y"] + ys.mean() * s, math.sqrt(len(xs) / math.pi) * s))
    return out


def match_source(layers, src_dir, source_path, margin=3.0):
    """Fix See-through's draw order against the original image.

    Its pseudo-depth sometimes puts a layer above parts that cover it in the source (a neck over the
    collar), and it inpaints parts the source never shows (the far ear) on top of the face. For each
    layer that makes the composite differ more from the source than leaving it out, try every draw
    position and keep the best; hide it when no position beats leaving it out.
    Returns (reordered layers, names of layers to hide)."""
    src = np.asarray(Image.open(source_path).convert("RGBA"), dtype=np.float32)
    height, width = src.shape[:2]
    target = src[..., :3] * (src[..., 3:4] / 255)  # premultiplied
    planes = []
    for l in layers:  # each layer resized to source pixels and placed on a full-size canvas
        im = Image.open(os.path.join(src_dir, l["file"])).convert("RGBA")
        im = im.resize((max(1, round(l["w"] * l["scale"])), max(1, round(l["h"] * l["scale"]))), Image.LANCZOS)
        canvas = Image.new("RGBA", (width, height))
        canvas.alpha_composite(im, (round(l["x"]), round(l["y"])))
        planes.append(np.asarray(canvas, dtype=np.float32))

    def error(order, i, crop):
        rgb = np.zeros(target[crop].shape, np.float32)
        alpha = np.zeros(rgb.shape[:2] + (1,), np.float32)
        for k in order:
            p = planes[k][crop]
            a = p[..., 3:4] / 255
            rgb = p[..., :3] * a + rgb * (1 - a)
            alpha = a + alpha * (1 - a)
        return float(np.abs(rgb * alpha - target[crop]).mean(-1)[planes[i][crop][..., 3] > 20].mean())

    order, hidden = list(range(len(layers))), set()
    for i in range(len(layers)):
        ys, xs = np.nonzero(planes[i][..., 3] > 20)
        if len(xs) < 50:
            continue
        crop = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
        rest = [k for k in order if k != i]
        without = error(rest, i, crop)
        if error(order, i, crop) <= without + margin:
            continue
        err, pos = min((error(rest[:p] + [i] + rest[p:], i, crop), p) for p in range(len(rest) + 1))
        name = layers[i]["name"]
        if err + margin < without:
            order = rest[:pos] + [i] + rest[pos:]
            above = layers[rest[pos - 1]]["name"] if pos else "(bottom)"
            print(f"source check: moved {name} above {above}")
        else:
            hidden.add(name)
            print(f"source check: hid {name} (not visible in the source)")
    return [layers[k] for k in order], hidden


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("layers_dir")
    ap.add_argument("out_dir")
    ap.add_argument("id")
    ap.add_argument("--source", help="the image sent to See-through; fixes draw order and hides layers it never shows")
    a = ap.parse_args()

    layers = json.load(open(os.path.join(a.layers_dir, "layers.json")))["layers"]
    hidden = set()
    if a.source:
        layers, hidden = match_source(layers, a.layers_dir, a.source)
    pixels = {l["name"]: np.array(Image.open(os.path.join(a.layers_dir, l["file"])).convert("RGBA")) for l in layers}
    src_w = max(l["x"] + l["w"] * l["scale"] for l in layers)
    src_h = max(l["y"] + l["h"] * l["scale"] for l in layers)
    names = {l["name"] for l in layers}
    face, neck, top, bottom = (Box(layers, n) for n in ("face", "neck", "topwear", "bottomwear"))
    cx_img = (face.cx + top.cx) / 2

    def spine(px, py):  # source px (y down) -> skeleton units (y up, origin between the feet)
        return px - cx_img, src_h - py

    # ---- bones ----
    bones = Bones()
    bones.add("root", None, (0, 0))
    bones.add("hips", "root", spine(bottom.cx, bottom.y0))
    bones.add("torso", "hips", spine(top.cx, bottom.y0), 90, top.h)
    bones.add("neck", "torso", spine(neck.cx, neck.y1 - neck.h * 0.25), 90, neck.h * 0.5)
    bones.add("head", "neck", spine(face.cx, neck.y0 + neck.h * 0.35), 90, face.h)
    for side in ("l", "r"):
        eye = Box(layers, f"eyewhite-{side}", f"irides-{side}", f"eyelash-{side}")
        bones.add(f"eye_{side}", "head", spine(eye.cx, eye.cy))
    mouth = Box(layers, "mouth")
    bones.add("mouth", "head", spine(mouth.cx, mouth.cy))
    if "earwear" in names:
        ear = Box(layers, "earwear")
        bones.add("earrings", "head", spine(ear.cx, ear.y0), -90, ear.h)
    for side in ("l", "r"):
        if f"handwear-{side}" in names:
            arm = Box(layers, f"handwear-{side}")
            inner = arm.x0 if arm.cx > top.cx else arm.x1  # shoulder: top edge, body side
            bones.add(f"arm_{side}", "torso", spine((inner + arm.cx) / 2, arm.y0 + arm.h * 0.05), -90, arm.h)

    # Hair: per layer, a left and a right chain of 3 bones hanging from the scalp line.
    hair_rigs = {}  # layer name -> (box, scalp, chain prefix)
    for layer_name, prefix, scalp in (("front hair", "hairF", 0.22), ("back hair", "hairB", 0.3)):
        if layer_name not in names:
            continue
        box = Box(layers, layer_name)
        seg = (1 - scalp) / 3
        for side, fx in (("l", -0.25), ("r", 0.25)):
            parent = "head"
            for k in range(3):
                bone = f"{prefix}_{side}{k + 1}"
                bones.add(bone, parent, spine(box.cx + fx * box.w, box.y0 + (scalp + k * seg) * box.h), -90, seg * box.h)
                parent = bone
        hair_rigs[layer_name] = (box, scalp, prefix)

    tw = next(l for l in layers if l["name"] == "topwear")
    bust = find_bust(tw, pixels["topwear"][..., 3], pixels["topwear"][..., :3].astype(float), neck.cx)
    if bust:
        for side, (bx, by, _) in zip(("l", "r"), bust):
            bones.add(f"chest_{side}", "torso", spine(bx, by))
    else:
        print("bust area not found in topwear: chest stays rigid")

    def hair_weights(box, scalp, prefix):
        seg = (1 - scalp) / 3
        centers = [scalp / 2] + [scalp + (k + 0.5) * seg for k in range(3)]

        def at(sx, sy):
            t = min(max((sy - box.y0) / box.h, centers[0]), centers[-1])
            i = max(k for k in range(3) if centers[k] <= t)
            f = (t - centers[i]) / (centers[i + 1] - centers[i])
            right = 1 / (1 + math.exp(-(sx - box.cx) / (0.12 * box.w)))
            out = {}
            for k, wt in ((i, 1 - f), (i + 1, f)):
                if k == 0:
                    out["head"] = out.get("head", 0) + wt
                else:
                    out[f"{prefix}_r{k}"] = out.get(f"{prefix}_r{k}", 0) + wt * right
                    out[f"{prefix}_l{k}"] = out.get(f"{prefix}_l{k}", 0) + wt * (1 - right)
            return out
        return at

    def chest_weights(sx, sy):
        out, total = {}, 0.0
        for side, (bx, by, r) in zip(("l", "r"), bust):
            u = math.hypot(sx - bx, sy - by) / (1.6 * r)
            wt = (1 - u * u) ** 2 if u < 1 else 0.0
            if wt:
                out[f"chest_{side}"] = wt
                total += wt
        if total > 1:
            out = {k: v / total for k, v in out.items()}
            total = 1
        out["torso"] = 1 - total
        return out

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
        # hidden layers keep their attachment in the skin so an animation can still show them
        slots.append({"name": name, "bone": bone, **({} if l["name"] in hidden else {"attachment": name})})
        alpha = pixels[l["name"]][..., 3]
        if l["name"] in hair_rigs:
            att = weighted_mesh(l, alpha, bones, hair_weights(*hair_rigs[l["name"]]), spine)
        elif l["name"] == "topwear" and bust:
            att = weighted_mesh(l, alpha, bones, chest_weights, spine)
        else:
            x, y = bones.to_local(bone, *spine(l["x"] + l["w"] * l["scale"] / 2, l["y"] + l["h"] * l["scale"] / 2))
            att = {"x": round(x, 2), "y": round(y, 2), "rotation": -bones.world[bone][3],
                   "scaleX": l["scale"], "scaleY": l["scale"], "width": l["w"], "height": l["h"]}
        attachments[name] = {name: att}
    with open(os.path.join(a.out_dir, f"{a.id}.atlas"), "w") as f:
        f.write("\n".join(atlas) + "\n")

    # ---- physics ----
    physics = []
    for _, _, prefix in hair_rigs.values():
        for side in ("l", "r"):
            for k, strength in ((1, 140), (2, 110), (3, 90)):  # looser toward the tips
                physics.append({"name": f"{prefix}_{side}{k}", "bone": f"{prefix}_{side}{k}", "rotate": 1,
                                "inertia": 0.5, "strength": strength, "damping": 0.85, "mass": 1})
    if "earrings" in bones:
        physics.append({"name": "earrings", "bone": "earrings", "rotate": 1, "inertia": 1, "strength": 60, "damping": 0.8, "mass": 1})
    if bust:
        for side in ("l", "r"):
            physics.append({"name": f"chest_{side}", "bone": f"chest_{side}", "x": 0.4, "y": 1,
                            "inertia": 0.8, "strength": 90, "damping": 0.7, "mass": 1.5})

    # ---- idle animation (3 s loop) ----
    dur, n = 3.0, 24

    def times():
        return [round(dur * i / n, 4) for i in range(n + 1)]

    def wave(amp, phase=0.0, base=0.0, sharp=1.0):
        # sharp > 1 makes the inhale quicker than the exhale (a breath, not a pure sine)
        return [round(base + amp * math.copysign(abs(math.sin(2 * math.pi * (i / n + phase))) ** (1 / sharp),
                                                 math.sin(2 * math.pi * (i / n + phase))), 4) for i in range(n + 1)]

    def keys1(values):
        return [{"time": t, "value": v} for t, v in zip(times(), values)]

    def keys2(xs, ys):
        return [{"time": t, "x": x, "y": y} for t, x, y in zip(times(), xs, ys)]

    zeros, ones = [0.0] * (n + 1), [1.0] * (n + 1)
    blink = [{"time": 0, "x": 1, "y": 1}, {"time": 1.9, "x": 1, "y": 1}, {"time": 1.96, "x": 1, "y": 0.1},
             {"time": 2.02, "x": 1, "y": 0.1}, {"time": 2.1, "x": 1, "y": 1}, {"time": dur, "x": 1, "y": 1}]
    breath = wave(1.0, 0, sharp=1.6)
    idle = {"bones": {
        # torso points up: its local x axis is vertical, so scale x is the chest rising;
        # its translate is in hips space (unrotated), so y lifts the upper body
        "torso": {"scale": keys2([1 + 0.008 * b for b in breath], ones),
                  "translate": keys2(zeros, [2.0 * b for b in breath])},
        "head": {"rotate": keys1(wave(1.8, 0.15)), "translate": keys2(wave(1.5, 0.05), wave(1.2, 0.3))},
        "eye_l": {"scale": blink}, "eye_r": {"scale": blink},
    }}
    if bust:  # translate is in torso space (x axis up); scale in chest-bone space (world-aligned, y up)
        for side in ("l", "r"):
            idle["bones"][f"chest_{side}"] = {"translate": keys2([3.0 * b for b in breath], zeros),
                                              "scale": keys2(ones, [1 + 0.015 * b for b in breath])}
    for side, sign in (("l", 1), ("r", -1)):
        if f"arm_{side}" in bones:
            idle["bones"][f"arm_{side}"] = {"rotate": keys1(wave(0.6 * sign, 0.1))}
    if hair_rigs:  # a light breeze so the strands keep moving even when the head is nearly still
        idle["physics"] = {c["name"]: {"wind": keys1(wave(6.0, 0.4))} for c in physics if c["name"].startswith("hair")}

    skeleton = {
        "skeleton": {"spine": SPINE_VERSION, "x": -cx_img, "y": 0, "width": round(src_w), "height": round(src_h),
                     "images": "./", "audio": ""},
        "bones": bones.json(),
        "slots": slots,
        "physics": physics,
        "skins": [{"name": "default", "attachments": attachments}],
        "animations": {"idle": idle},
    }
    with open(os.path.join(a.out_dir, f"{a.id}.json"), "w") as f:
        json.dump(skeleton, f, indent=1)
    meshes = sum(1 for v in attachments.values() for att in v.values() if att.get("type") == "mesh")
    print(f"{len(bones.world)} bones, {len(slots)} slots ({meshes} meshes), {len(physics)} physics, "
          f"page {page.width}x{page.height} -> {a.out_dir}/{a.id}.*")


if __name__ == "__main__":
    main()
