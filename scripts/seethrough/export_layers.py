# Export a See-through PSD to PNG layers + layers.json (bottom→top draw order).
#
# Coordinates in layers.json are in *source image* pixels, so layers from several
# See-through runs (e.g. a full-body run and an upper-body crop run) share one space.
# See-through pads the source to a square (centered) and resizes it to `resolution`;
# --src-size and --crop undo that mapping.
#
# usage: uv run --no-project --with psd-tools python scripts/seethrough/export_layers.py \
#          PSD OUT_DIR --src-size W H [--crop X Y]
import argparse
import json
import os

from psd_tools import PSDImage


def place_above(names: list[str], prefix: str, below: str) -> list[str]:
    """Move every layer named `prefix*` directly above the topmost layer named `below*`."""
    moving = [n for n in names if n.startswith(prefix)]
    rest = [n for n in names if not n.startswith(prefix)]
    anchors = [i for i, n in enumerate(rest) if n.startswith(below)]
    if not moving or not anchors:
        return names
    at = anchors[-1] + 1
    return rest[:at] + moving + rest[at:]


def fix_order(names: list[str]) -> list[str]:
    """See-through's pseudo-depth misorders some thin layers:
    - eyewhite above irides hides the pupils (HF Space run);
    - headwear (hairpins) below front hair hides them (2048 run)."""
    names = place_above(names, "irides", "eyewhite")
    return place_above(names, "headwear", "front hair")


def export(psd_path: str, out: str, src_size: tuple[int, int], crop: tuple[int, int] = (0, 0)) -> dict:
    """Write each layer as PNG plus layers.json into `out`; returns the layers.json content."""
    psd = PSDImage.open(psd_path)
    w, h = src_size
    side = max(w, h)
    scale = side / psd.width  # source px per PSD px
    pad_x, pad_y = (side - w) / 2, (side - h) / 2

    layers = {l.name: l for l in psd.descendants() if not l.is_group()}
    os.makedirs(out, exist_ok=True)
    entries = []
    for name in fix_order(list(layers)):  # psd-tools lists bottom→top
        layer = layers[name]
        im = layer.topil()
        if im is None:
            continue
        file = f"{name.replace(' ', '_')}.png"
        im.convert("RGBA").save(os.path.join(out, file))
        x0, y0, _, _ = layer.bbox
        entries.append({
            "name": name,
            "file": file,
            "x": round(x0 * scale - pad_x + crop[0], 2),
            "y": round(y0 * scale - pad_y + crop[1], 2),
            "w": im.width,
            "h": im.height,
            "scale": round(scale, 6),  # multiply layer px by this to get source px
        })
    meta = {"source": os.path.abspath(psd_path), "layers": entries}
    with open(os.path.join(out, "layers.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("psd")
    ap.add_argument("out")
    ap.add_argument("--src-size", type=int, nargs=2, required=True, metavar=("W", "H"),
                    help="size of the image that was sent to See-through")
    ap.add_argument("--crop", type=int, nargs=2, default=(0, 0), metavar=("X", "Y"),
                    help="offset of that image inside the original source")
    args = ap.parse_args()
    meta = export(args.psd, args.out, tuple(args.src_size), tuple(args.crop))
    print(f"{len(meta['layers'])} layers -> {args.out}")


if __name__ == "__main__":
    main()
