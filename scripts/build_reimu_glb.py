#!/usr/bin/env python3
"""Procedural glTF 2.0 (.glb) generator for a lightweight stylized chibi Hakurei Reimu.

Produces:
  - assets/reimu_face_atlas.png  (1024x512, 4x2 expression atlas)
  - assets/reimu_yinyang.png     (256x256, Hakurei Yin-Yang orb texture)
  - assets/reimu.glb             (standard glTF 2.0 binary, Y-up, facing +Z, ~200-350 KB)

Zero heavy dependencies: uses only Python stdlib + numpy + Pillow.
"""

from __future__ import annotations

import io
import json
import math
import os
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"

# Expression grid (4 cols x 2 rows) matching gl_renderer.py
EXPRESSION_GRID = {
    "neutral": (0, 0),
    "blink": (1, 0),
    "happy": (2, 0),
    "thinking": (3, 0),
    "working": (0, 1),
    "approval": (1, 1),
    "annoyed": (2, 1),
    "talking": (3, 1),
}


# ---------------------------------------------------------------------------
# 1. Texture generators (Anime Face Atlas + Yin-Yang Orb + Ofuda Talisman)
# ---------------------------------------------------------------------------

def _draw_anime_eye(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    side: int,  # -1 left (viewer's left), +1 right
    style: str = "neutral",
    gaze_x: float = 0.0,
    gaze_y: float = 0.0,
) -> None:
    """Draw one crisp Touhou-style crimson-mahogany anime eye."""
    ew, eh = 40.0, 46.0
    if style == "blink":
        # Relaxed downward-curved lashes
        pts = [
            (cx - ew * 0.95, cy + 4),
            (cx - ew * 0.35, cy + 12),
            (cx + ew * 0.35, cy + 12),
            (cx + ew * 0.95, cy + 4),
        ]
        draw.line(pts, fill=(46, 22, 24, 255), width=7, joint="curve")
        # Outer lash flick
        ox = cx + side * ew * 0.95
        draw.line([(ox, cy + 4), (ox + side * 8, cy - 1)], fill=(46, 22, 24, 255), width=5)
        return

    if style == "happy":
        # Joyful upward-arched ^ ^ eye
        pts = [
            (cx - ew * 0.92, cy + 10),
            (cx - ew * 0.35, cy - 12),
            (cx + ew * 0.35, cy - 12),
            (cx + ew * 0.92, cy + 10),
        ]
        draw.line(pts, fill=(46, 22, 24, 255), width=8, joint="curve")
        return

    if style == "annoyed":
        # Sharp comic > < eyes
        if side < 0:
            pts = [(cx - 24, cy - 14), (cx + 18, cy + 2), (cx - 24, cy + 16)]
        else:
            pts = [(cx + 24, cy - 14), (cx - 18, cy + 2), (cx + 24, cy + 16)]
        draw.line(pts, fill=(46, 22, 24, 255), width=8, joint="curve")
        return

    # Open eyes (neutral / thinking / working / approval / talking)
    if style == "working":
        eh = 34.0
    elif style == "approval":
        eh = 45.0
        ew = 36.0

    # Sclera (white)
    draw.ellipse((cx - ew, cy - eh * 0.85, cx + ew, cy + eh * 0.88), fill=(252, 250, 252, 255))

    # Soft upper sclera shadow
    draw.pieslice(
        (cx - ew, cy - eh * 0.85, cx + ew, cy + eh * 0.85),
        195, 345, fill=(224, 212, 222, 255),
    )

    # Iris center with gaze offset
    ix = cx + gaze_x * 9.0
    iy = cy + 2.0 + gaze_y * 7.0
    irx, iry = ew * 0.76, eh * 0.76

    # Deep crimson-brown outer iris
    draw.ellipse((ix - irx, iy - iry, ix + irx, iy + iry), fill=(104, 22, 28, 255))
    # Rich ruby mid iris
    draw.ellipse((ix - irx * 0.84, iy - iry * 0.84, ix + irx * 0.84, iy + iry * 0.84), fill=(176, 36, 46, 255))
    # Warm lower luminous crescent
    draw.ellipse((ix - irx * 0.68, iy - iry * 0.15, ix + irx * 0.68, iy + iry * 0.76), fill=(238, 102, 92, 255))
    # Bright amber-coral lower sparkle band
    draw.ellipse((ix - irx * 0.48, iy + iry * 0.18, ix + irx * 0.48, iy + iry * 0.64), fill=(255, 178, 134, 255))
    # Dark pupil
    prx, pry = irx * 0.42, iry * 0.46
    draw.ellipse((ix - prx, iy - pry, ix + prx, iy + pry), fill=(48, 12, 18, 255))
    # Upper iris dark shade
    draw.pieslice((ix - irx, iy - iry, ix + irx, iy + iry), 195, 345, fill=(68, 16, 22, 160))

    # Crisp anime specular highlights
    draw.ellipse((ix - irx * 0.56, iy - iry * 0.62, ix - irx * 0.08, iy - iry * 0.16), fill=(255, 255, 255, 255))
    draw.ellipse((ix + irx * 0.22, iy + iry * 0.14, ix + irx * 0.48, iy + iry * 0.40), fill=(255, 250, 245, 245))
    draw.ellipse((ix + irx * 0.16, iy - iry * 0.56, ix + irx * 0.34, iy - iry * 0.38), fill=(255, 255, 255, 220))

    # Upper eyelid thick lash arch
    lash_y = cy - eh * 0.85
    if style == "working":
        # Determined slightly lowered upper lid
        draw.chord((cx - ew - 4, lash_y - 6, cx + ew + 4, cy + 8), 185, 355, fill=(255, 232, 218, 255))
        draw.line(
            [(cx - ew - 3, cy - eh * 0.52 - side * 4), (cx, cy - eh * 0.66), (cx + ew + 3, cy - eh * 0.52 + side * 4)],
            fill=(40, 18, 20, 255), width=11, joint="curve",
        )
    else:
        draw.arc(
            (cx - ew - 3, lash_y - 4, cx + ew + 3, cy + eh * 0.72),
            195, 345, fill=(40, 18, 20, 255), width=11,
        )
        # Winged outer eyelash accent
        ox = cx + side * (ew + 1)
        oy = cy - eh * 0.32
        draw.polygon(
            [(ox - side * 4, oy - 4), (ox + side * 11, oy - 8), (ox + side * 2, oy + 5)],
            fill=(40, 18, 20, 255),
        )
    # Subtle lower rim & eyelid crease
    draw.arc((cx - ew * 0.75, cy - eh * 0.2, cx + ew * 0.75, cy + eh * 0.88), 25, 155, fill=(92, 52, 54, 180), width=3)
    draw.arc((cx - ew * 0.72, lash_y - 16, cx + ew * 0.72, cy + 8), 215, 325, fill=(138, 92, 84, 150), width=3)


def generate_face_atlas(out_path: Path) -> Image.Image:
    """Create 1024x512 (4x2 cells of 256x256) anime facial expression texture atlas."""
    cell = 256
    atlas = Image.new("RGBA", (cell * 4, cell * 2), (255, 232, 218, 255))

    for name, (col, row) in EXPRESSION_GRID.items():
        # Render at 2x supersampling for silky smooth anti-aliased lines
        tile = Image.new("RGBA", (cell * 2, cell * 2), (255, 232, 218, 255))
        draw = ImageDraw.Draw(tile, "RGBA")
        # Soft rosy blush layer
        blush_layer = Image.new("RGBA", tile.size, (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(blush_layer, "RGBA")
        blush_alpha = 115 if name in ("happy", "annoyed") else 78
        bdraw.ellipse((84, 286, 174, 332), fill=(255, 134, 142, blush_alpha))
        bdraw.ellipse((338, 286, 428, 332), fill=(255, 134, 142, blush_alpha))
        blush_layer = blush_layer.filter(ImageFilter.GaussianBlur(radius=14))
        tile.alpha_composite(blush_layer)
        draw = ImageDraw.Draw(tile, "RGBA")

        # Subtle blush slash lines for happy/annoyed
        if name in ("happy", "annoyed"):
            for bx in (110, 128, 146, 366, 384, 402):
                draw.line([(bx, 304), (bx - 6, 318)], fill=(238, 102, 118, 165), width=3)

        # Eyes
        gaze_x = 0.75 if name == "thinking" else 0.0
        gaze_y = -0.35 if name == "thinking" else 0.0
        _draw_anime_eye(draw, 168, 244, -1, style=name, gaze_x=gaze_x, gaze_y=gaze_y)
        _draw_anime_eye(draw, 344, 244, +1, style=name, gaze_x=gaze_x, gaze_y=gaze_y)

        # Eyebrows (dark mahogany)
        brow_col = (72, 34, 30, 255)
        if name == "working":
            draw.line([(126, 174), (206, 194)], fill=brow_col, width=7)
            draw.line([(386, 174), (306, 194)], fill=brow_col, width=7)
        elif name == "annoyed":
            draw.line([(126, 168), (208, 196)], fill=brow_col, width=8)
            draw.line([(386, 168), (304, 196)], fill=brow_col, width=8)
            # Cute crimson comic cross-vein on forehead right
            vx, vy = 398, 144
            for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                draw.arc(
                    (vx + dx * 2 - 14, vy + dy * 2 - 14, vx + dx * 2 + 14, vy + dy * 2 + 14),
                    0, 360, fill=(214, 48, 56, 0),
                )
            draw.line([(vx - 14, vy - 6), (vx - 5, vy - 5), (vx - 6, vy - 14)], fill=(218, 42, 54, 240), width=5)
            draw.line([(vx + 14, vy - 6), (vx + 5, vy - 5), (vx + 6, vy - 14)], fill=(218, 42, 54, 240), width=5)
            draw.line([(vx - 14, vy + 6), (vx - 5, vy + 5), (vx - 6, vy + 14)], fill=(218, 42, 54, 240), width=5)
            draw.line([(vx + 14, vy + 6), (vx + 5, vy + 5), (vx + 6, vy + 14)], fill=(218, 42, 54, 240), width=5)
        elif name == "approval":
            draw.arc((122, 152, 210, 194), 195, 345, fill=brow_col, width=6)
            draw.arc((302, 152, 390, 194), 195, 345, fill=brow_col, width=6)
        elif name == "thinking":
            draw.line([(128, 182), (206, 174)], fill=brow_col, width=6)
            draw.line([(306, 186), (386, 168)], fill=brow_col, width=6)
        else:
            draw.arc((124, 166, 208, 204), 205, 335, fill=brow_col, width=6)
            draw.arc((304, 166, 388, 204), 205, 335, fill=brow_col, width=6)

        # Delicate anime nose shadow dot
        draw.polygon([(256, 294), (252, 304), (260, 304)], fill=(220, 172, 156, 200))

        # Mouth
        mouth_line = (102, 44, 48, 255)
        if name == "happy":
            draw.chord((226, 326, 286, 376), 0, 180, fill=(224, 92, 102, 255), outline=mouth_line, width=5)
            draw.ellipse((238, 354, 274, 372), fill=(248, 148, 152, 255))
        elif name == "talking":
            draw.ellipse((236, 334, 276, 374), fill=(210, 76, 88, 255), outline=mouth_line, width=5)
            draw.ellipse((244, 354, 268, 370), fill=(246, 144, 148, 255))
        elif name == "approval":
            draw.ellipse((242, 338, 270, 368), fill=(216, 88, 98, 255), outline=mouth_line, width=5)
        elif name == "thinking":
            draw.line([(238, 352), (254, 346), (274, 350)], fill=mouth_line, width=5, joint="curve")
        elif name == "annoyed":
            draw.line([(232, 356), (244, 344), (256, 356), (268, 344), (280, 356)], fill=mouth_line, width=5, joint="curve")
        elif name == "working":
            # Confident smirk
            draw.arc((228, 326, 286, 362), 18, 150, fill=mouth_line, width=5)
        else:
            # Cute gentle smile (neutral & blink)
            draw.arc((232, 328, 280, 360), 20, 160, fill=mouth_line, width=5)

        tile_small = tile.resize((cell, cell), Image.Resampling.LANCZOS)
        atlas.paste(tile_small, (col * cell, row * cell))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    atlas.save(out_path, "PNG", optimize=True)
    return atlas


def generate_yinyang_texture(out_path: Path) -> Image.Image:
    """Create 256x256 crisp Hakurei red-and-white Yin-Yang (Taijitu) planar texture."""
    sz = 512
    img = Image.new("RGBA", (sz, sz), (250, 246, 244, 255))
    draw = ImageDraw.Draw(img)
    cx = cy = sz // 2
    r = 224
    # Outer crimson border ring
    draw.ellipse((cx - r - 12, cy - r - 12, cx + r + 12, cy + r + 12), fill=(196, 26, 42, 255))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(252, 248, 245, 255))
    # Right crimson semicircle
    draw.pieslice((cx - r, cy - r, cx + r, cy + r), 270, 90, fill=(214, 30, 46, 255))
    # S-curve inner lobes
    hr = r // 2
    draw.ellipse((cx - hr, cy - r, cx + hr, cy), fill=(214, 30, 46, 255))
    draw.ellipse((cx - hr, cy, cx + hr, cy + r), fill=(252, 248, 245, 255))
    # Yin-Yang contrasting dots
    dr = r // 5
    draw.ellipse((cx - dr, cy - hr - dr, cx + dr, cy - hr + dr), fill=(252, 248, 245, 255))
    draw.ellipse((cx - dr, cy + hr - dr, cx + dr, cy + hr + dr), fill=(214, 30, 46, 255))
    img_out = img.resize((256, 256), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img_out.save(out_path, "PNG", optimize=True)
    return img_out


def generate_ofuda_texture(out_path: Path) -> Image.Image:
    """Create 128x256 Hakurei crimson-bordered paper spell talisman (ofuda) texture."""
    img = Image.new("RGBA", (128, 256), (252, 246, 234, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((8, 8, 119, 247), outline=(204, 32, 44, 255), width=6)
    draw.rectangle((18, 18, 109, 237), outline=(204, 32, 44, 255), width=2)
    # Stylized geometric shrine calligraphy strokes (bold crimson)
    ink = (188, 26, 38, 255)
    draw.ellipse((46, 34, 82, 70), outline=ink, width=5)
    draw.line([(64, 30), (64, 220)], fill=ink, width=6)
    for y in (92, 126, 160, 194):
        draw.line([(36, y), (92, y - 6)], fill=ink, width=5)
    draw.line([(40, 108), (88, 146)], fill=ink, width=4)
    draw.line([(88, 108), (40, 146)], fill=ink, width=4)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    return img


# ---------------------------------------------------------------------------
# 2. Procedural Mesh Primitives (smooth normals, clean UVs, numpy float32)
# ---------------------------------------------------------------------------

class MeshData:
    def __init__(self, positions: np.ndarray, normals: np.ndarray, uvs: np.ndarray, indices: np.ndarray):
        self.positions = np.asarray(positions, dtype=np.float32)
        self.normals = np.asarray(normals, dtype=np.float32)
        self.uvs = np.asarray(uvs, dtype=np.float32)
        self.indices = np.asarray(indices, dtype=np.uint16)

    def translate(self, dx: float, dy: float, dz: float) -> "MeshData":
        self.positions = self.positions + np.array([dx, dy, dz], dtype=np.float32)
        return self

    def scale(self, sx: float, sy: float, sz: float) -> "MeshData":
        self.positions = self.positions * np.array([sx, sy, sz], dtype=np.float32)
        inv = np.array([1.0 / sx, 1.0 / sy, 1.0 / sz], dtype=np.float32)
        n = self.normals * inv
        lengths = np.linalg.norm(n, axis=1, keepdims=True)
        self.normals = n / np.maximum(lengths, 1e-6)
        return self

    def rotate_xyz(self, rx_deg: float = 0.0, ry_deg: float = 0.0, rz_deg: float = 0.0) -> "MeshData":
        rx, ry, rz = map(math.radians, (rx_deg, ry_deg, rz_deg))
        mx = np.array([[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]], dtype=np.float32)
        my = np.array([[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]], dtype=np.float32)
        mz = np.array([[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]], dtype=np.float32)
        m = mz @ my @ mx
        self.positions = self.positions @ m.T
        self.normals = self.normals @ m.T
        lengths = np.linalg.norm(self.normals, axis=1, keepdims=True)
        self.normals = self.normals / np.maximum(lengths, 1e-6)
        return self


def compute_smooth_normals(pos: np.ndarray, indices: np.ndarray) -> np.ndarray:
    normals = np.zeros_like(pos, dtype=np.float32)
    tris = indices.reshape(-1, 3)
    v0 = pos[tris[:, 0]]
    v1 = pos[tris[:, 1]]
    v2 = pos[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    for k in range(3):
        np.add.at(normals, tris[:, k], fn)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    return (normals / np.maximum(lengths, 1e-6)).astype(np.float32)


def merge_meshes(meshes: List[MeshData]) -> MeshData:
    pos_list, nrm_list, uv_list, idx_list = [], [], [], []
    offset = 0
    for m in meshes:
        pos_list.append(m.positions)
        nrm_list.append(m.normals)
        uv_list.append(m.uvs)
        idx_list.append((m.indices.astype(np.uint32) + offset).astype(np.uint16))
        offset += len(m.positions)
    return MeshData(
        np.vstack(pos_list),
        np.vstack(nrm_list),
        np.vstack(uv_list),
        np.concatenate(idx_list),
    )


def make_uv_sphere(rx: float, ry: float, rz: float, segs: int = 24, rings: int = 16) -> MeshData:
    pos, nrm, uvs, idx = [], [], [], []
    for j in range(rings + 1):
        v = j / rings
        phi = v * math.pi
        sp, cp = math.sin(phi), math.cos(phi)
        for i in range(segs + 1):
            u = i / segs
            theta = u * 2.0 * math.pi
            st, ct = math.sin(theta), math.cos(theta)
            x, y, z = sp * st, cp, sp * ct
            pos.append((x * rx, y * ry, z * rz))
            nx, ny, nz = x / max(rx, 1e-5), y / max(ry, 1e-5), z / max(rz, 1e-5)
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            nrm.append((nx / ln, ny / ln, nz / ln))
            uvs.append((u, v))
    stride = segs + 1
    for j in range(rings):
        for i in range(segs):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            idx.extend([a, c, b, b, c, d])
    return MeshData(np.array(pos), np.array(nrm), np.array(uvs), np.array(idx))


def make_anime_head(segs: int = 32, rings: int = 24) -> MeshData:
    """Sculpted chibi anime head: full rounded cranium, soft cheeks, gently tapered chin."""
    pos, uvs, idx = [], [], []
    rx, ry, rz = 0.285, 0.270, 0.265
    for j in range(rings + 1):
        v = j / rings
        phi = v * math.pi
        sp, cp = math.sin(phi), math.cos(phi)
        # Taper lower jaw & chin gently for cute anime silhouette
        taper = 1.0
        chin_pull = 0.0
        if cp < 0.0:
            t = -cp  # 0 at equator -> 1 at chin bottom
            taper = 1.0 - 0.16 * (t ** 1.6)
            chin_pull = 0.025 * (t * (1.0 - t))
        for i in range(segs + 1):
            u = i / segs
            theta = u * 2.0 * math.pi
            st, ct = math.sin(theta), math.cos(theta)
            # Subtle cheek fullness on front-lower sides
            cheek = 0.0
            if cp < 0.05 and cp > -0.65 and ct > 0.15:
                cheek = 0.012 * math.sin(abs(st) * math.pi) * (ct ** 0.8)
            x = sp * st * rx * taper + (cheek if st >= 0 else -cheek)
            y = cp * ry
            z = sp * ct * rz * taper + (chin_pull if ct > 0 else 0.0)
            pos.append((x, y, z))
            uvs.append((u, v))
    stride = segs + 1
    for j in range(rings):
        for i in range(segs):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            idx.extend([a, c, b, b, c, d])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_face_plate(segs: int = 24, rings: int = 18) -> MeshData:
    """Conformal front face mesh hugging the anime head, UV-mapped to cell (0,0) of 4x2 atlas."""
    pos, uvs, idx = [], [], []
    rx, ry, rz = 0.289, 0.273, 0.269  # +0.004 outward offset prevents z-fighting
    theta_max = math.radians(54.0)
    phi_min = math.radians(56.0)
    phi_max = math.radians(144.0)
    for j in range(rings + 1):
        fv = j / rings
        phi = phi_min + fv * (phi_max - phi_min)
        sp, cp = math.sin(phi), math.cos(phi)
        taper = 1.0
        chin_pull = 0.0
        if cp < 0.0:
            t = -cp
            taper = 1.0 - 0.16 * (t ** 1.6)
            chin_pull = 0.025 * (t * (1.0 - t))
        for i in range(segs + 1):
            fu = i / segs
            # fu=0 -> viewer's left (-X), fu=1 -> viewer's right (+X)
            theta = -theta_max + fu * (2.0 * theta_max)
            st, ct = math.sin(theta), math.cos(theta)
            cheek = 0.0
            if cp < 0.05 and cp > -0.65 and ct > 0.15:
                cheek = 0.012 * math.sin(abs(st) * math.pi) * (ct ** 0.8)
            x = sp * st * rx * taper + (cheek if st >= 0 else -cheek)
            y = cp * ry
            z = sp * ct * rz * taper + (chin_pull if ct > 0 else 0.0)
            pos.append((x, y, z))
            # Map directly into cell (0,0) of 4x2 atlas: u in [0, 0.25], v in [0, 0.5]
            uvs.append((fu * 0.25, fv * 0.5))
    stride = segs + 1
    for j in range(rings):
        for i in range(segs):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            # Winding facing +Z
            idx.extend([a, c, b, b, c, d])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_lathe(
    profile: List[Tuple[float, float]],  # list of (radius, y) from top to bottom or bottom to top
    segs: int = 24,
    pleat_count: int = 0,
    pleat_amp: float = 0.0,
    cap_top: bool = True,
    cap_bottom: bool = True,
) -> MeshData:
    """Revolve a 2D (radius, y) profile around Y axis with optional pleated skirt ripples."""
    # Ensure profile ordered from high Y to low Y for consistent outward CCW winding
    if profile[0][1] < profile[-1][1]:
        profile = list(reversed(profile))

    pos, uvs, idx = [], [], []
    rings = len(profile) - 1
    for j, (r_base, y) in enumerate(profile):
        v = j / max(rings, 1)
        for i in range(segs + 1):
            u = i / segs
            theta = u * 2.0 * math.pi
            pleat = 0.0
            if pleat_count > 0 and pleat_amp > 0.0:
                pleat = pleat_amp * v * math.cos(pleat_count * theta)
            r = max(0.0005, r_base + pleat)
            pos.append((r * math.sin(theta), y, r * math.cos(theta)))
            uvs.append((u, v))

    stride = segs + 1
    for j in range(rings):
        for i in range(segs):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            idx.extend([a, c, b, b, c, d])

    if cap_top and profile[0][0] > 0.002:
        center_idx = len(pos)
        pos.append((0.0, profile[0][1], 0.0))
        uvs.append((0.5, 0.0))
        for i in range(segs):
            idx.extend([center_idx, i, i + 1])

    if cap_bottom and profile[-1][0] > 0.002:
        center_idx = len(pos)
        base_row = rings * stride
        pos.append((0.0, profile[-1][1], 0.0))
        uvs.append((0.5, 1.0))
        for i in range(segs):
            idx.extend([center_idx, base_row + i + 1, base_row + i])

    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_box(wx: float, hy: float, dz: float) -> MeshData:
    """Centered axis-aligned box with crisp per-face normals."""
    hx, hh, hd = wx * 0.5, hy * 0.5, dz * 0.5
    faces = [
        # +Z front
        ((-hx, -hh, hd), (hx, -hh, hd), (hx, hh, hd), (-hx, hh, hd), (0, 0, 1)),
        # -Z back
        ((hx, -hh, -hd), (-hx, -hh, -hd), (-hx, hh, -hd), (hx, hh, -hd), (0, 0, -1)),
        # +X right
        ((hx, -hh, hd), (hx, -hh, -hd), (hx, hh, -hd), (hx, hh, hd), (1, 0, 0)),
        # -X left
        ((-hx, -hh, -hd), (-hx, -hh, hd), (-hx, hh, hd), (-hx, hh, -hd), (-1, 0, 0)),
        # +Y top
        ((-hx, hh, hd), (hx, hh, hd), (hx, hh, -hd), (-hx, hh, -hd), (0, 1, 0)),
        # -Y bottom
        ((-hx, -hh, -hd), (hx, -hh, -hd), (hx, -hh, hd), (-hx, -hh, hd), (0, -1, 0)),
    ]
    pos, nrm, uvs, idx = [], [], [], []
    for f_i, (p0, p1, p2, p3, n) in enumerate(faces):
        base = f_i * 4
        pos.extend([p0, p1, p2, p3])
        nrm.extend([n, n, n, n])
        uvs.extend([(0, 1), (1, 1), (1, 0), (0, 0)])
        idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return MeshData(np.array(pos), np.array(nrm), np.array(uvs), np.array(idx))


def make_hair_strand(
    length: float,
    width: float,
    thickness: float,
    curve_z: float = 0.04,
    curve_x: float = 0.0,
    steps: int = 8,
) -> MeshData:
    """Tapered curved anime hair lock starting at Y=0 going down to Y=-length."""
    ring_pts = [
        (0.0, 1.0),
        (0.75, 0.65),
        (1.0, 0.0),
        (0.75, -0.65),
        (0.0, -1.0),
        (-0.75, -0.65),
        (-1.0, 0.0),
        (-0.75, 0.65),
    ]
    n_ring = len(ring_pts)
    pos, uvs, idx = [], [], []
    for s in range(steps + 1):
        t = s / steps
        # Taper softly near root and sharply at tip
        w_scale = math.sin(min(1.0, t * 1.15) * math.pi * 0.5) * (1.0 - 0.88 * (t ** 1.8))
        w_scale = max(0.04, w_scale)
        cy = -t * length
        cz = curve_z * math.sin(t * math.pi * 0.85)
        cx = curve_x * (t ** 1.4)
        for k, (px, pz) in enumerate(ring_pts):
            pos.append((cx + px * width * 0.5 * w_scale, cy, cz + pz * thickness * 0.5 * w_scale))
            uvs.append((k / n_ring, t))
    for s in range(steps):
        for k in range(n_ring):
            kn = (k + 1) % n_ring
            a = s * n_ring + k
            b = s * n_ring + kn
            c = (s + 1) * n_ring + k
            d = (s + 1) * n_ring + kn
            idx.extend([a, b, c, b, d, c])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_yinyang_sphere(radius: float, segs: int = 22, rings: int = 14) -> MeshData:
    """Sphere with front/back planar UVs so the circular Yin-Yang Taijitu renders cleanly."""
    mesh = make_uv_sphere(radius, radius, radius, segs=segs, rings=rings)
    # Planar projection onto XY normalized to [0.06, 0.94] so both front & back show a crisp Yin-Yang
    u = 0.5 + (mesh.positions[:, 0] / max(radius, 1e-5)) * 0.46
    v = 0.5 - (mesh.positions[:, 1] / max(radius, 1e-5)) * 0.46
    mesh.uvs = np.stack([u, v], axis=1).astype(np.float32)
    return mesh


def make_back_hair_shell(segs: int = 28, rings: int = 14) -> MeshData:
    """Smooth, cohesive shoulder-length back hair bob with soft scalloped bottom edge (zero gaps)."""
    pos, uvs, idx = [], [], []
    # Covers back + sides from theta = +72 deg around +/-180 deg to -72 deg (leaving face wide open)
    theta_start = math.radians(74.0)
    theta_end = math.radians(360.0 - 74.0)
    for j in range(rings + 1):
        v = j / rings  # 0 at upper crown -> 1 at scalloped shoulder tips
        for i in range(segs + 1):
            u = i / segs
            theta = theta_start + u * (theta_end - theta_start)
            # Soft layered tips along the bottom hem
            scallop = 0.032 * math.sin(u * 6.0 * math.pi) ** 2 * (v ** 2)
            # Vertical profile: hugs top of head, flares softly outward toward shoulders
            y = 0.16 - v * 0.56 - scallop
            r_x = 0.308 + 0.045 * (v ** 1.3) - 0.015 * math.sin(v * math.pi)
            r_z = 0.302 + 0.055 * (v ** 1.4)
            # Slightly thicker toward center back
            x = r_x * math.sin(theta)
            z = r_z * math.cos(theta) - 0.025
            pos.append((x, y, z))
            uvs.append((u, v))
    stride = segs + 1
    for j in range(rings):
        for i in range(segs):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            idx.extend([a, c, b, b, c, d])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_ribbon_wing(side: int) -> MeshData:
    """Sculpted plump iconic giant Hakurei bow loop extending outward along +X or -X."""
    segs_u, segs_v = 18, 12
    pos, uvs, idx = [], [], []
    for j in range(segs_v + 1):
        v = j / segs_v
        ang = v * 2.0 * math.pi
        ca, sa = math.cos(ang), math.sin(ang)
        for i in range(segs_u + 1):
            u = i / segs_u  # 0 at knot -> 1 at outer wing tip
            # Iconic oversized flared Hakurei shrine maiden ribbon bow
            x = side * (0.032 + u * 0.36)
            wing_h = 0.058 + 0.172 * math.sin(u * math.pi * 0.78) * (0.48 + 0.52 * u)
            wing_t = 0.024 + 0.030 * math.sin(u * math.pi)
            tip_pinch = 1.0 - 0.42 * (u ** 4)
            y = sa * wing_h * tip_pinch + 0.075 * (u ** 1.25)
            z = ca * wing_t * tip_pinch - 0.025 * (u ** 1.4)
            pos.append((x, y, z))
            uvs.append((u, v))
    stride = segs_u + 1
    for j in range(segs_v):
        for i in range(segs_u):
            a = j * stride + i
            b = a + 1
            c = a + stride
            d = c + 1
            if side > 0:
                idx.extend([a, b, c, b, d, c])
            else:
                idx.extend([a, c, b, b, c, d])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_ribbon_tail(side: int, length: float = 0.34) -> MeshData:
    """Flowing flat-sculpted dangling ribbon tail starting at Y=0 going down."""
    steps = 10
    pos, uvs, idx = [], [], []
    thick = 0.012
    for s in range(steps + 1):
        t = s / steps
        w = 0.042 + 0.042 * t
        y = -t * length
        x = side * (0.04 * t + 0.025 * math.sin(t * math.pi))
        z = -0.025 * math.sin(t * math.pi * 0.9) - 0.02 * t
        # V-notch at bottom tip
        notch = 0.032 if s == steps else 0.0
        # 4 verts around rectangular cross section
        ring = [
            (x - w * 0.5, y, z + thick * 0.5),
            (x + w * 0.5, y, z + thick * 0.5),
            (x + w * 0.5, y + notch * 0.15, z - thick * 0.5),
            (x - w * 0.5, y + notch * 0.15, z - thick * 0.5),
        ]
        for k, pt in enumerate(ring):
            pos.append(pt)
            uvs.append((k / 4.0, t))
    for s in range(steps):
        for k in range(4):
            kn = (k + 1) % 4
            a = s * 4 + k
            b = s * 4 + kn
            c = (s + 1) * 4 + k
            d = (s + 1) * 4 + kn
            idx.extend([a, c, b, b, c, d])
    pos_arr = np.array(pos, dtype=np.float32)
    idx_arr = np.array(idx, dtype=np.uint16)
    nrm_arr = compute_smooth_normals(pos_arr, idx_arr)
    return MeshData(pos_arr, nrm_arr, np.array(uvs, dtype=np.float32), idx_arr)


def make_shide_streamer(side: int) -> MeshData:
    """Crisp zig-zag white paper shide strip hanging from the Hakurei gohei."""
    parts = []
    x = side * 0.028
    y = 0.0
    for step in range(4):
        seg = make_box(0.055, 0.068, 0.008)
        angle = 22.0 * side * (1 if step % 2 == 0 else -1)
        seg.rotate_xyz(0, 0, angle)
        seg.translate(x + side * (0.016 if step % 2 == 1 else 0.0), y - step * 0.052, 0.005 * (step % 2))
        parts.append(seg)
    return merge_meshes(parts)


# ---------------------------------------------------------------------------
# 3. Assemble Hakurei Reimu Scene Graph & Export glTF 2.0 (.glb)
# ---------------------------------------------------------------------------

class GlbBuilder:
    def __init__(self) -> None:
        self.bin_chunks: List[bytes] = []
        self.bin_len = 0
        self.buffer_views: List[dict] = []
        self.accessors: List[dict] = []
        self.images: List[dict] = []
        self.textures: List[dict] = []
        self.samplers: List[dict] = [
            {"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}  # LINEAR + CLAMP
        ]
        self.materials: List[dict] = []
        self.meshes: List[dict] = []
        self.nodes: List[dict] = []

    def _append_bytes(self, data: bytes, target: Optional[int] = None) -> int:
        # 4-byte align
        pad = (-len(data)) % 4
        if pad:
            data = data + b"\x00" * pad
        offset = self.bin_len
        self.bin_chunks.append(data)
        self.bin_len += len(data)
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(data) - pad}
        if target is not None:
            bv["target"] = target
        idx = len(self.buffer_views)
        self.buffer_views.append(bv)
        return idx

    def add_image_png(self, img: Image.Image, name: str) -> int:
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        bv = self._append_bytes(buf.getvalue())
        img_idx = len(self.images)
        self.images.append({"name": name, "bufferView": bv, "mimeType": "image/png"})
        tex_idx = len(self.textures)
        self.textures.append({"sampler": 0, "source": img_idx})
        return tex_idx

    def add_material(
        self,
        name: str,
        rgba: Tuple[float, float, float, float],
        roughness: float = 0.85,
        metallic: float = 0.0,
        tex_idx: Optional[int] = None,
        emissive: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        double_sided: bool = False,
        extras: Optional[dict] = None,
    ) -> int:
        pbr: Dict[str, object] = {
            "baseColorFactor": list(rgba),
            "roughnessFactor": roughness,
            "metallicFactor": metallic,
        }
        if tex_idx is not None:
            pbr["baseColorTexture"] = {"index": tex_idx}
        mat: Dict[str, object] = {
            "name": name,
            "pbrMetallicRoughness": pbr,
            "doubleSided": double_sided,
        }
        if any(c > 0.0 for c in emissive):
            mat["emissiveFactor"] = list(emissive)
        if extras:
            mat["extras"] = extras
        idx = len(self.materials)
        self.materials.append(mat)
        return idx

    def add_mesh(self, name: str, primitives: List[Tuple[MeshData, int]]) -> int:
        gltf_prims = []
        for mesh, mat_idx in primitives:
            bv_pos = self._append_bytes(mesh.positions.tobytes(), target=34962)
            bv_nrm = self._append_bytes(mesh.normals.tobytes(), target=34962)
            bv_uv = self._append_bytes(mesh.uvs.tobytes(), target=34962)
            bv_idx = self._append_bytes(mesh.indices.tobytes(), target=34963)

            acc_pos = len(self.accessors)
            self.accessors.append({
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(mesh.positions),
                "type": "VEC3",
                "min": mesh.positions.min(axis=0).tolist(),
                "max": mesh.positions.max(axis=0).tolist(),
            })
            acc_nrm = len(self.accessors)
            self.accessors.append({
                "bufferView": bv_nrm,
                "componentType": 5126,
                "count": len(mesh.normals),
                "type": "VEC3",
            })
            acc_uv = len(self.accessors)
            self.accessors.append({
                "bufferView": bv_uv,
                "componentType": 5126,
                "count": len(mesh.uvs),
                "type": "VEC2",
            })
            acc_idx = len(self.accessors)
            self.accessors.append({
                "bufferView": bv_idx,
                "componentType": 5123,
                "count": len(mesh.indices),
                "type": "SCALAR",
                "min": [int(mesh.indices.min())],
                "max": [int(mesh.indices.max())],
            })
            gltf_prims.append({
                "attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm, "TEXCOORD_0": acc_uv},
                "indices": acc_idx,
                "material": mat_idx,
            })
        idx = len(self.meshes)
        self.meshes.append({"name": name, "primitives": gltf_prims})
        return idx

    def add_node(
        self,
        name: str,
        mesh_idx: Optional[int] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotation: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0),
        scale: Tuple[float, float, float] = (1.0, 1.0, 1.0),
        children: Optional[List[int]] = None,
    ) -> int:
        node: Dict[str, object] = {"name": name}
        if mesh_idx is not None:
            node["mesh"] = mesh_idx
        if translation != (0.0, 0.0, 0.0):
            node["translation"] = list(translation)
        if rotation != (0.0, 0.0, 0.0, 1.0):
            node["rotation"] = list(rotation)
        if scale != (1.0, 1.0, 1.0):
            node["scale"] = list(scale)
        if children:
            node["children"] = list(children)
        idx = len(self.nodes)
        self.nodes.append(node)
        return idx

    def write_glb(self, out_path: Path, root_nodes: List[int]) -> None:
        bin_data = b"".join(self.bin_chunks)
        gltf = {
            "asset": {
                "version": "2.0",
                "generator": "reimu-agent procedural glTF 2.0 builder",
                "extras": {"expression_grid": EXPRESSION_GRID, "atlas_cols": 4, "atlas_rows": 2},
            },
            "scene": 0,
            "scenes": [{"name": "Hakurei_Reimu", "nodes": root_nodes}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "materials": self.materials,
            "textures": self.textures,
            "images": self.images,
            "samplers": self.samplers,
            "accessors": self.accessors,
            "bufferViews": self.buffer_views,
            "buffers": [{"byteLength": len(bin_data)}],
        }
        json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
        json_pad = (-len(json_bytes)) % 4
        if json_pad:
            json_bytes += b" " * json_pad
        bin_pad = (-len(bin_data)) % 4
        if bin_pad:
            bin_data += b"\x00" * bin_pad

        total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            # GLB header
            f.write(struct.pack("<III", 0x46546C67, 2, total_length))
            # JSON chunk
            f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
            f.write(json_bytes)
            # BIN chunk
            f.write(struct.pack("<II", len(bin_data), 0x004E4942))
            f.write(bin_data)


def build_reimu_glb(out_path: Path = ASSETS_DIR / "reimu.glb") -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    face_img = generate_face_atlas(ASSETS_DIR / "reimu_face_atlas.png")
    yinyang_img = generate_yinyang_texture(ASSETS_DIR / "reimu_yinyang.png")
    ofuda_img = generate_ofuda_texture(ASSETS_DIR / "reimu_ofuda.png")

    b = GlbBuilder()
    tex_face = b.add_image_png(face_img, "reimu_face_atlas")
    tex_yinyang = b.add_image_png(yinyang_img, "reimu_yinyang")
    tex_ofuda = b.add_image_png(ofuda_img, "reimu_ofuda")

    # Materials (anime palette tuned for toon shading)
    m_skin = b.add_material("Skin", (1.0, 0.91, 0.855, 1.0), roughness=0.82)
    m_face = b.add_material(
        "Face_Atlas", (1.0, 1.0, 1.0, 1.0), roughness=0.85, tex_idx=tex_face,
        extras={"is_face_atlas": True, "cols": 4, "rows": 2},
    )
    m_hair = b.add_material("Hair_Mahogany", (0.21, 0.11, 0.10, 1.0), roughness=0.58)
    m_red = b.add_material("Miko_Red", (0.84, 0.12, 0.17, 1.0), roughness=0.72, double_sided=True)
    m_red_dark = b.add_material("Miko_Red_Trim", (0.64, 0.08, 0.13, 1.0), roughness=0.72, double_sided=True)
    m_white = b.add_material("Miko_White", (0.97, 0.96, 0.95, 1.0), roughness=0.78, double_sided=True)
    m_yellow = b.add_material("Ascot_Yellow", (0.98, 0.80, 0.22, 1.0), roughness=0.65)
    m_gold = b.add_material("Gold_Accent", (0.95, 0.76, 0.24, 1.0), roughness=0.35, metallic=0.35)
    m_wood = b.add_material("Gohei_Wood", (0.72, 0.50, 0.30, 1.0), roughness=0.70)
    m_shoe = b.add_material("Shoe_Dark", (0.20, 0.13, 0.13, 1.0), roughness=0.68)
    m_yinyang = b.add_material(
        "YinYang_Orb", (1.0, 1.0, 1.0, 1.0), roughness=0.35, tex_idx=tex_yinyang,
        emissive=(0.14, 0.06, 0.06), extras={"is_orb": True},
    )
    m_ofuda = b.add_material(
        "Ofuda_Paper", (1.0, 1.0, 1.0, 1.0), roughness=0.8, tex_idx=tex_ofuda,
        emissive=(0.10, 0.04, 0.04), double_sided=True, extras={"is_ofuda": True},
    )

    # --- LEGS (origin at hip socket Y=0.42) ---
    def build_leg(side: int) -> int:
        thigh = make_lathe([(0.062, 0.0), (0.056, -0.14), (0.048, -0.22)], segs=16)
        sock = make_lathe([(0.050, -0.21), (0.046, -0.35), (0.042, -0.38)], segs=16)
        shoe = make_uv_sphere(0.055, 0.036, 0.088, segs=16, rings=10).translate(0.0, -0.388, 0.024)
        strap = make_box(0.088, 0.016, 0.022).translate(0.0, -0.362, 0.018)
        mesh_id = b.add_mesh(
            f"Leg_{'L' if side < 0 else 'R'}",
            [(thigh, m_skin), (sock, m_white), (shoe, m_shoe), (strap, m_red)],
        )
        return b.add_node(
            f"Leg_{'L' if side < 0 else 'R'}",
            mesh_idx=mesh_id,
            translation=(side * 0.095, 0.42, 0.0),
        )

    node_leg_l = build_leg(-1)
    node_leg_r = build_leg(+1)

    # --- SKIRT + RUFFLED PETTICOAT (origin at waist Y=0.58) ---
    skirt_profile = [
        (0.125, 0.06),
        (0.165, 0.01),
        (0.240, -0.10),
        (0.315, -0.24),
        (0.355, -0.33),
    ]
    skirt_red = make_lathe(skirt_profile, segs=40, pleat_count=16, pleat_amp=0.016, cap_bottom=False)
    # Clean white band trim offset outward so it never z-fights with skirt_red
    skirt_trim = make_lathe(
        [(0.336, -0.272), (0.354, -0.306)],
        segs=40, pleat_count=16, pleat_amp=0.016, cap_top=False, cap_bottom=False,
    )
    # Fluffy ruffled white petticoat peeking under red skirt
    petticoat = make_lathe(
        [(0.18, -0.10), (0.31, -0.31), (0.345, -0.365), (0.28, -0.375)],
        segs=44, pleat_count=22, pleat_amp=0.018, cap_top=False, cap_bottom=True,
    )
    mesh_skirt = b.add_mesh("Skirt_Hakama", [(skirt_red, m_red), (skirt_trim, m_white), (petticoat, m_white)])
    node_skirt = b.add_node("Skirt", mesh_idx=mesh_skirt, translation=(0.0, 0.58, 0.0))

    # --- TORSO (Hakurei red vest + white kimono collar + yellow ascot tie) ---
    vest = make_lathe(
        [(0.115, 0.30), (0.145, 0.24), (0.152, 0.14), (0.132, 0.03), (0.138, -0.02)],
        segs=24,
    )
    # White blouse base peeking at shoulders/waist
    blouse_collar = make_lathe([(0.124, 0.315), (0.148, 0.265), (0.120, 0.22)], segs=24)
    # Crisp V-collar lapel strips (white with red inner trim)
    lapel_l = make_box(0.055, 0.145, 0.025).rotate_xyz(0, 0, -24).translate(-0.048, 0.24, 0.125)
    lapel_r = make_box(0.055, 0.145, 0.025).rotate_xyz(0, 0, 24).translate(0.048, 0.24, 0.125)
    inner_l = make_box(0.018, 0.13, 0.028).rotate_xyz(0, 0, -24).translate(-0.032, 0.238, 0.130)
    inner_r = make_box(0.018, 0.13, 0.028).rotate_xyz(0, 0, 24).translate(0.032, 0.238, 0.130)
    # Iconic Yellow Ascot Tie at chest
    tie_knot = make_uv_sphere(0.034, 0.026, 0.026, segs=12, rings=8).translate(0.0, 0.205, 0.148)
    tie_l = make_box(0.034, 0.095, 0.016).rotate_xyz(-8, 0, -18).translate(-0.026, 0.152, 0.156)
    tie_r = make_box(0.034, 0.095, 0.016).rotate_xyz(-8, 0, 18).translate(0.026, 0.152, 0.156)
    # Small gold shrine buttons / clasps on front vest
    btn_1 = make_uv_sphere(0.014, 0.014, 0.010, segs=10, rings=8).translate(0.0, 0.105, 0.152)
    btn_2 = make_uv_sphere(0.014, 0.014, 0.010, segs=10, rings=8).translate(0.0, 0.045, 0.144)
    # Neck
    neck = make_lathe([(0.056, 0.375), (0.062, 0.295)], segs=16)

    mesh_torso = b.add_mesh(
        "Torso_Miko",
        [
            (vest, m_red),
            (merge_meshes([blouse_collar, lapel_l, lapel_r]), m_white),
            (merge_meshes([inner_l, inner_r]), m_red_dark),
            (merge_meshes([tie_knot, tie_l, tie_r]), m_yellow),
            (merge_meshes([btn_1, btn_2]), m_gold),
            (neck, m_skin),
        ],
    )

    # --- ARMS & DETACHED WHITE MIKO SLEEVES (origin at shoulder) ---
    def build_arm(side: int, with_gohei: bool = False) -> int:
        # Bare chibi upper shoulder + arm tie ribbon
        shoulder = make_uv_sphere(0.052, 0.052, 0.052, segs=14, rings=10).translate(side * 0.02, -0.01, 0.0)
        arm_tie = make_lathe([(0.062, -0.052), (0.064, -0.072)], segs=16).translate(side * 0.035, 0.0, 0.0)
        # Billowing detached white miko sleeve (flares downward cleanly!)
        sleeve = make_lathe(
            [(0.056, -0.055), (0.088, -0.14), (0.120, -0.24), (0.132, -0.30)],
            segs=20,
        ).translate(side * 0.042, 0.0, 0.008)
        # Signature red cuff stripe on sleeve edge
        cuff = make_lathe([(0.124, -0.268), (0.135, -0.302)], segs=20, cap_top=False, cap_bottom=False).translate(
            side * 0.042, 0.0, 0.008
        )
        # Cute rounded chibi hand peeking out from sleeve
        hand = make_uv_sphere(0.044, 0.042, 0.044, segs=14, rings=10).translate(side * 0.048, -0.315, 0.025)
        mesh_arm = b.add_mesh(
            f"Arm_{'L' if side < 0 else 'R'}",
            [(merge_meshes([shoulder, hand]), m_skin), (sleeve, m_white), (merge_meshes([arm_tie, cuff]), m_red)],
        )
        children = []
        if with_gohei:
            # Hakurei Gohei (purification wand) held clearly outside right sleeve!
            rod = make_lathe([(0.013, 0.40), (0.015, -0.10)], segs=12)
            crossbar = make_box(0.115, 0.018, 0.018).translate(0.0, 0.365, 0.0)
            wrap_red = make_lathe([(0.018, 0.02), (0.018, -0.06)], segs=12)
            shide_l = make_shide_streamer(-1).translate(-0.025, 0.355, 0.0)
            shide_r = make_shide_streamer(+1).translate(+0.025, 0.355, 0.0)
            mesh_gohei = b.add_mesh(
                "Gohei_Wand",
                [(merge_meshes([rod, crossbar]), m_wood), (wrap_red, m_red), (merge_meshes([shide_l, shide_r]), m_white)],
            )
            node_gohei = b.add_node(
                "Gohei",
                mesh_idx=mesh_gohei,
                translation=(side * 0.115, -0.275, 0.115),
            )
            children.append(node_gohei)
        return b.add_node(
            f"Arm_{'L' if side < 0 else 'R'}",
            mesh_idx=mesh_arm,
            translation=(side * 0.165, 0.275, 0.0),
            children=children,
        )

    node_arm_l = build_arm(-1, with_gohei=False)
    node_arm_r = build_arm(+1, with_gohei=True)

    # --- HEAD, FACE ATLAS, HAIR, WHITE HAIR TUBES, GIANT HAKUREI BOW ---
    head_base = make_anime_head(segs=32, rings=24)
    ear_l = make_uv_sphere(0.036, 0.048, 0.032, segs=10, rings=8).translate(-0.275, -0.035, -0.01)
    ear_r = make_uv_sphere(0.036, 0.048, 0.032, segs=10, rings=8).translate(+0.275, -0.035, -0.01)
    face_plate = make_face_plate(segs=24, rings=18)

    # Hair crown + cohesive sculpted back bob + parted wispy front bangs
    hair_parts: List[MeshData] = []
    # Main rounded hair cap sitting higher & slightly back so eyes & brows are 100% clear!
    crown = make_uv_sphere(0.308, 0.258, 0.286, segs=28, rings=18)
    crown.translate(0.0, 0.095, -0.045)
    hair_parts.append(crown)

    # Full, smooth double-sided back hair bob shell (zero gaps from rear view!)
    hair_parts.append(make_back_hair_shell(segs=28, rings=14))

    # Front anime bangs (smooth forehead curtain starting cleanly inside crown, wispy tips touching brow line)
    bang_specs = [
        (-0.215, 0.215, 0.160, 0.265, 0.105, 0.056, 0.055, -0.022),
        (-0.140, 0.235, 0.205, 0.225, 0.112, 0.054, 0.058, -0.014),
        (-0.058, 0.242, 0.228, 0.212, 0.108, 0.052, 0.058, -0.008),
        (+0.058, 0.242, 0.228, 0.212, 0.108, 0.052, 0.058, +0.008),
        (+0.140, 0.235, 0.205, 0.225, 0.112, 0.054, 0.058, +0.014),
        (+0.215, 0.215, 0.160, 0.265, 0.105, 0.056, 0.055, +0.022),
        # Center delicate v-wisp parting
        (0.000, 0.244, 0.236, 0.195, 0.072, 0.044, 0.056, 0.000),
    ]
    for bx, by, bz, blen, bw, bt, bcz, bcx in bang_specs:
        hair_parts.append(make_hair_strand(blen, bw, bt, curve_z=bcz, curve_x=bcx).translate(bx, by, bz))

    m_hair_ds = b.add_material("Hair_Mahogany_DS", (0.21, 0.11, 0.10, 1.0), roughness=0.58, double_sided=True)
    mesh_hair = b.add_mesh("Hair_Main", [(merge_meshes(hair_parts), m_hair_ds)])
    node_hair = b.add_node("Hair_Main", mesh_idx=mesh_hair)

    # Iconic front sidelocks with WHITE HAIR TUBES (signature Hakurei Reimu detail!)
    def build_sidelock(side: int) -> int:
        lock = make_hair_strand(0.46, 0.082, 0.068, curve_z=0.035, curve_x=side * 0.022)
        tube = make_lathe([(0.042, -0.18), (0.044, -0.29)], segs=16)
        tie_top = make_lathe([(0.047, -0.175), (0.047, -0.192)], segs=16)
        tie_bot = make_lathe([(0.047, -0.280), (0.047, -0.296)], segs=16)
        mesh_sl = b.add_mesh(
            f"Sidelock_{'L' if side < 0 else 'R'}",
            [(lock, m_hair), (tube, m_white), (merge_meshes([tie_top, tie_bot]), m_red)],
        )
        return b.add_node(
            f"Sidelock_{'L' if side < 0 else 'R'}",
            mesh_idx=mesh_sl,
            translation=(side * 0.245, 0.115, 0.135),
        )

    node_sl_l = build_sidelock(-1)
    node_sl_r = build_sidelock(+1)

    # Iconic GIANT HAKUREI RED BOW + animated dangling ribbon tails cleanly draped behind back hair!
    bow_knot = make_uv_sphere(0.066, 0.060, 0.052, segs=14, rings=10)
    bow_wing_l = make_ribbon_wing(-1)
    bow_wing_r = make_ribbon_wing(+1)
    mesh_bow = b.add_mesh("Hakurei_Bow", [(merge_meshes([bow_knot, bow_wing_l, bow_wing_r]), m_red)])

    mesh_tail_l = b.add_mesh("Ribbon_Tail_L", [(make_ribbon_tail(-1, 0.44), m_red)])
    mesh_tail_r = b.add_mesh("Ribbon_Tail_R", [(make_ribbon_tail(+1, 0.44), m_red)])
    node_tail_l = b.add_node("Ribbon_Tail_L", mesh_idx=mesh_tail_l, translation=(-0.055, -0.02, -0.125))
    node_tail_r = b.add_node("Ribbon_Tail_R", mesh_idx=mesh_tail_r, translation=(+0.055, -0.02, -0.125))

    node_bow = b.add_node(
        "Bow_Root",
        mesh_idx=mesh_bow,
        translation=(0.0, 0.285, -0.155),
        children=[node_tail_l, node_tail_r],
    )

    mesh_head = b.add_mesh("Head_Skin", [(merge_meshes([head_base, ear_l, ear_r]), m_skin)])
    mesh_face = b.add_mesh("Face_Plate", [(face_plate, m_face)])
    node_face = b.add_node("Face_Plate", mesh_idx=mesh_face)
    node_head = b.add_node(
        "Head_Pivot",
        mesh_idx=mesh_head,
        translation=(0.0, 0.59, 0.0),  # Neck pivot relative to Torso (Torso at Y=0.58 -> head center Y=1.17)
        children=[node_face, node_hair, node_sl_l, node_sl_r, node_bow],
    )

    node_torso = b.add_node(
        "Torso",
        mesh_idx=mesh_torso,
        translation=(0.0, 0.58, 0.0),
        children=[node_head, node_arm_l, node_arm_r],
    )

    node_hip = b.add_node(
        "Body_Hip",
        children=[node_leg_l, node_leg_r, node_skirt, node_torso],
    )

    # --- FLOATING HAKUREI YIN-YANG ORBS (animated aura with crisp planar Taijitu!) ---
    orb_mesh = b.add_mesh("YinYang_Orb", [(make_yinyang_sphere(0.092, segs=22, rings=14), m_yinyang)])
    node_orb_l = b.add_node("YinYang_Orb_L", mesh_idx=orb_mesh, translation=(-0.48, 0.96, 0.08))
    node_orb_r = b.add_node("YinYang_Orb_R", mesh_idx=orb_mesh, translation=(+0.48, 1.06, -0.08))
    node_orbs = b.add_node("Orbs_Orbit", children=[node_orb_l, node_orb_r])

    # --- FLOATING OFUDA SPELL TALISMANS (appear/orbit when working/casting!) ---
    ofuda_mesh = b.add_mesh("Ofuda_Card", [(make_box(0.075, 0.145, 0.006), m_ofuda)])
    ofuda_nodes = []
    for k in range(3):
        ang = k * (2.0 * math.pi / 3.0)
        ox = math.cos(ang) * 0.42
        oz = math.sin(ang) * 0.42
        ofuda_nodes.append(b.add_node(f"Ofuda_{k}", mesh_idx=ofuda_mesh, translation=(ox, 0.82, oz)))
    node_ofuda_ring = b.add_node("Ofuda_Ring", children=ofuda_nodes)

    node_root = b.add_node("Reimu_Root", children=[node_hip, node_orbs, node_ofuda_ring])
    b.write_glb(out_path, [node_root])
    return out_path


if __name__ == "__main__":
    path = build_reimu_glb()
    size_kb = path.stat().st_size / 1024.0
    print(f"Built {path} ({size_kb:.1f} KB)")
