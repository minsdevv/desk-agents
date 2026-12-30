#!/usr/bin/env python3
"""Slice 2x2 generated chibi sprite sheets and remove chroma backgrounds cleanly.

Uses border-connected flood-fill + anti-aliased edge despill (numpy + scipy + PIL)
so interior white/blush/eye details stay 100% solid while outer edges are razor-clean.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "assets" / "sprites_raw"
OUT_DIR = ROOT / "assets" / "sprites"

QUAD_NAMES = [
    ("idle", 0, 0),
    ("working", 1, 0),
    ("happy", 0, 1),
    ("annoyed", 1, 1),
]


def _remove_chroma_bg(
    img: Image.Image,
    key_mode: str = "green",  # "green" or "magenta"
    hard_dist: float = 95.0,
    soft_dist: float = 155.0,
) -> Image.Image:
    rgba = np.array(img.convert("RGBA"), dtype=np.float32)
    h, w, _ = rgba.shape
    rgb = rgba[:, :, :3]

    # Sample background key color from 8 border patches
    samples = np.concatenate([
        rgb[:12, :12].reshape(-1, 3),
        rgb[:12, -12:].reshape(-1, 3),
        rgb[-12:, :12].reshape(-1, 3),
        rgb[-12:, -12:].reshape(-1, 3),
    ], axis=0)
    key_rgb = np.median(samples, axis=0)

    # Color distance from key color
    dist = np.linalg.norm(rgb - key_rgb[None, None, :], axis=2)

    # Also compute chroma dominance so pure green/magenta background is caught cleanly
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    if key_mode == "green":
        chroma_dom = g - np.maximum(r, b)
        is_bg_candidate = (dist < soft_dist) | ((chroma_dom > 45.0) & (dist < 195.0))
    else:  # magenta
        chroma_dom = np.minimum(r, b) - g
        is_bg_candidate = (dist < soft_dist) | ((chroma_dom > 45.0) & (dist < 195.0))

    # Flood-fill from outer border so interior pixels are NEVER punched out!
    labeled, _ = ndimage.label(is_bg_candidate)
    border_labels = set(np.unique(labeled[0, :])) | set(np.unique(labeled[-1, :])) | set(np.unique(labeled[:, 0])) | set(np.unique(labeled[:, -1]))
    border_labels.discard(0)
    bg_mask = np.isin(labeled, list(border_labels))

    # Also catch enclosed background pockets (e.g. armpit/sleeve gaps) that aren't border-connected
    if key_mode == "green":
        strong_key = (chroma_dom > 28.0) & (g > 110.0) & (dist < 155.0)
    else:
        strong_key = (chroma_dom > 45.0) & (dist < 110.0)
    bg_mask = bg_mask | strong_key

    # Build smooth anti-aliased alpha along the 2px boundary of bg_mask
    fg_mask = ~bg_mask
    # Remove tiny stray islands (< 0.15% of cell area)
    fg_labeled, n_fg = ndimage.label(fg_mask)
    if n_fg > 1:
        counts = np.bincount(fg_labeled.ravel())
        counts[0] = 0
        min_area = max(40, int(h * w * 0.0015))
        keep = counts >= min_area
        if not np.any(keep):
            keep[np.argmax(counts)] = True
        fg_mask = keep[fg_labeled]
        bg_mask = ~fg_mask

    alpha = np.where(fg_mask, 255.0, 0.0)
    # Soft feather + chroma despill on 2px outer fringe of foreground
    fringe = fg_mask & ndimage.binary_dilation(bg_mask, iterations=2)
    if np.any(fringe):
        f_dist = dist[fringe]
        # Feather pixels still very close to key color
        t = np.clip((f_dist - hard_dist) / max(soft_dist - hard_dist, 1.0), 0.0, 1.0)
        # Keep dark ink outlines opaque! Only feather bright chroma fringe pixels
        lum = (r[fringe] + g[fringe] + b[fringe]) / 3.0
        is_dark_ink = (lum < 85.0) & (chroma_dom[fringe] < 20.0)
        alpha[fringe] = np.where(is_dark_ink, 255.0, np.where(chroma_dom[fringe] > 18.0, t * 255.0, 255.0))

        # Despill remaining chroma tint on fringe pixels
        if key_mode == "green":
            cap = np.maximum(r[fringe], b[fringe]) * 1.04
            rgba[fringe, 1] = np.minimum(g[fringe], cap)
        else:
            # Neutralize magenta spill on edges
            spill = np.maximum(0.0, chroma_dom[fringe])
            rgba[fringe, 0] = np.clip(r[fringe] - spill * 0.65, 0.0, 255.0)
            rgba[fringe, 2] = np.clip(b[fringe] - spill * 0.65, 0.0, 255.0)

    rgba[:, :, 3] = np.clip(alpha, 0.0, 255.0)
    # Zero out fully transparent RGB to keep PNG compression tiny
    zero_a = rgba[:, :, 3] < 4.0
    rgba[zero_a] = 0.0
    return Image.fromarray(rgba.astype(np.uint8), "RGBA")


def _normalize_sprite(im: Image.Image, target_size: int = 256, pad: int = 12) -> Image.Image:
    """Crop tightly to character alpha bounds and place anchored at bottom-center."""
    alpha = np.array(im)[:, :, 3]
    ys, xs = np.where(alpha > 20)
    if len(xs) == 0:
        return Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    crop = im.crop((x0, y0, x1, y1))

    avail = target_size - pad * 2
    scale = min(avail / max(crop.width, 1), avail / max(crop.height, 1))
    nw = max(1, int(round(crop.width * scale)))
    nh = max(1, int(round(crop.height * scale)))
    resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    ox = (target_size - nw) // 2
    oy = target_size - pad - nh  # bottom-anchored so feet stay level across poses!
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def process_sheet(char_id: str, raw_path: Path, key_mode: str, target_size: int = 256) -> Path:
    sheet = Image.open(raw_path).convert("RGBA")
    w, h = sheet.size
    hw, hh = w // 2, h // 2
    # Trim 1.5% border around each quadrant in case generator painted a faint edge
    inset_x = max(2, int(hw * 0.015))
    inset_y = max(2, int(hh * 0.015))

    char_out = OUT_DIR / char_id
    char_out.mkdir(parents=True, exist_ok=True)
    preview = Image.new("RGBA", (target_size * 4, target_size), (30, 24, 38, 255))

    for idx, (pose_name, qx, qy) in enumerate(QUAD_NAMES):
        box = (
            qx * hw + inset_x,
            qy * hh + inset_y,
            (qx + 1) * hw - inset_x,
            (qy + 1) * hh - inset_y,
        )
        quad = sheet.crop(box)
        cleaned = _remove_chroma_bg(quad, key_mode=key_mode)
        norm = _normalize_sprite(cleaned, target_size=target_size)
        out_file = char_out / f"{pose_name}.png"
        norm.save(out_file, "PNG", optimize=True)
        preview.alpha_composite(norm, (idx * target_size, 0))
        print(f"  [{char_id}] {pose_name} -> {out_file} ({out_file.stat().st_size / 1024:.1f} KB)")

    preview_path = ROOT / "assets" / "previews" / f"{char_id}_2d_strip.png"
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    preview.save(preview_path, "PNG", optimize=True)
    return preview_path


def main() -> int:
    jobs = [
        ("reimu", RAW_DIR / "reimu_sheet_raw.png", "green"),
        ("cirno", RAW_DIR / "cirno_sheet_raw.png", "magenta"),
    ]
    ran = 0
    for cid, raw, mode in jobs:
        if raw.is_file():
            p = process_sheet(cid, raw, mode)
            print(f"Saved preview strip: {p}")
            ran += 1
        else:
            print(f"Skipping {cid}: {raw} not found yet")
    return 0 if ran > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
