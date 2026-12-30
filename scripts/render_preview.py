#!/usr/bin/env python3
"""Software cel-shaded multi-angle preview renderer for assets/reimu.glb.

Renders front, 3/4, back, and mood poses directly from the binary .glb so we can
visually verify proportions, textures, UVs, and normals without needing a display.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desk_agents.animations import AgentMood, ReimuAnimator
from desk_agents.glb_loader import compute_world_matrices, load_glb, mat4_look_at, mat4_perspective


def render_glb_software(
    glb_path: Path,
    width: int = 360,
    height: int = 440,
    eye: Tuple[float, float, float] = (0.0, 0.96, 2.75),
    target: Tuple[float, float, float] = (0.0, 0.88, 0.0),
    mood: AgentMood = AgentMood.IDLE,
    t_step: float = 0.0,
) -> Image.Image:
    scene = load_glb(glb_path)
    anim = ReimuAnimator()
    anim.set_mood(mood)
    pose = anim.step(t_step)
    world_mats = compute_world_matrices(scene, pose.overrides)

    proj = mat4_perspective(36.0, width / height, 0.1, 20.0)
    view = mat4_look_at(eye, target)
    vp = proj @ view

    # Soft dark shrine twilight gradient background
    bg = np.zeros((height, width, 4), dtype=np.uint8)
    ys = np.linspace(0.0, 1.0, height)[:, None]
    bg[:, :, 0] = (28 + 18 * (1 - ys)).astype(np.uint8)
    bg[:, :, 1] = (22 + 12 * (1 - ys)).astype(np.uint8)
    bg[:, :, 2] = (34 + 22 * (1 - ys)).astype(np.uint8)
    bg[:, :, 3] = 255
    color_buf = bg.copy()
    z_buf = np.full((height, width), np.inf, dtype=np.float32)

    light_dir = np.array([0.42, 0.72, 0.65], dtype=np.float32)
    light_dir /= np.linalg.norm(light_dir)

    tex_arrays = [
        np.frombuffer(tex.rgba_bytes, dtype=np.uint8).reshape((tex.height, tex.width, 4))
        for tex in scene.textures
    ]

    for node in scene.nodes:
        if node.mesh_index is None:
            continue
        model = world_mats[node.index]
        # Skip collapsed nodes (e.g. hidden Ofuda)
        if np.linalg.norm(model[:3, 0]) < 1e-3:
            continue
        mvp = vp @ model
        normal_mat = np.linalg.inv(model[:3, :3]).T
        mesh = scene.meshes[node.mesh_index]

        for prim in mesh.primitives:
            mat = scene.materials[prim.material_index]
            is_face = bool(mat.extras.get("is_face_atlas"))
            tex_arr = tex_arrays[mat.texture_index] if mat.texture_index is not None else None

            n_verts = len(prim.positions)
            pos_h = np.hstack([prim.positions, np.ones((n_verts, 1), dtype=np.float32)])
            clip = pos_h @ mvp.T
            w = clip[:, 3:4]
            ndc = clip[:, :3] / np.where(np.abs(w) < 1e-5, 1e-5, w)
            sx = (ndc[:, 0] * 0.5 + 0.5) * width
            sy = (0.5 - ndc[:, 1] * 0.5) * height
            sz = ndc[:, 2]

            wnrm = prim.normals @ normal_mat.T
            wnrm /= np.maximum(np.linalg.norm(wnrm, axis=1, keepdims=True), 1e-6)

            uvs = prim.uvs.copy()
            if is_face:
                uvs[:, 0] += pose.atlas_col * 0.25
                uvs[:, 1] += pose.atlas_row * 0.5

            tris = prim.indices.reshape(-1, 3)
            # Rasterize each triangle (fast vectorized bbox per tri)
            for i0, i1, i2 in tris:
                x0, y0, z0 = sx[i0], sy[i0], sz[i0]
                x1, y1, z1 = sx[i1], sy[i1], sz[i1]
                x2, y2, z2 = sx[i2], sy[i2], sz[i2]
                area = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
                if not mat.double_sided and area > 0:
                    # Screen Y is flipped, so CCW in NDC has area < 0
                    continue
                if abs(area) < 1e-3:
                    continue
                min_x = max(0, int(math.floor(min(x0, x1, x2))))
                max_x = min(width - 1, int(math.ceil(max(x0, x1, x2))))
                min_y = max(0, int(math.floor(min(y0, y1, y2))))
                max_y = min(height - 1, int(math.ceil(max(y0, y1, y2))))
                if min_x > max_x or min_y > max_y:
                    continue

                xs_g, ys_g = np.meshgrid(
                    np.arange(min_x, max_x + 1, dtype=np.float32) + 0.5,
                    np.arange(min_y, max_y + 1, dtype=np.float32) + 0.5,
                )
                w0 = ((x1 - xs_g) * (y2 - ys_g) - (y1 - ys_g) * (x2 - xs_g)) / area
                w1 = ((x2 - xs_g) * (y0 - ys_g) - (y2 - ys_g) * (x0 - xs_g)) / area
                w2 = 1.0 - w0 - w1
                inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
                if not np.any(inside):
                    continue

                zp = w0 * z0 + w1 * z1 + w2 * z2
                sub_z = z_buf[min_y : max_y + 1, min_x : max_x + 1]
                mask = inside & (zp < sub_z)
                if not np.any(mask):
                    continue

                sub_z[mask] = zp[mask]
                b0, b1, b2 = w0[mask], w1[mask], w2[mask]
                # Interpolated normal + anime cel shading
                nx = b0 * wnrm[i0, 0] + b1 * wnrm[i1, 0] + b2 * wnrm[i2, 0]
                ny = b0 * wnrm[i0, 1] + b1 * wnrm[i1, 1] + b2 * wnrm[i2, 1]
                nz = b0 * wnrm[i0, 2] + b1 * wnrm[i1, 2] + b2 * wnrm[i2, 2]
                nl = np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-6)
                ndotl = (nx * light_dir[0] + ny * light_dir[1] + nz * light_dir[2]) / nl
                # 2-band anime toon ramp (keep face bright & even!)
                if is_face:
                    shade = np.where(ndotl > -0.15, 1.0, 0.90)
                else:
                    shade = np.where(ndotl > 0.25, 1.04, np.where(ndotl > -0.12, 0.84, 0.66))

                if tex_arr is not None:
                    u = np.clip(b0 * uvs[i0, 0] + b1 * uvs[i1, 0] + b2 * uvs[i2, 0], 0.0, 0.999)
                    v = np.clip(b0 * uvs[i0, 1] + b1 * uvs[i1, 1] + b2 * uvs[i2, 1], 0.0, 0.999)
                    tx = (u * tex_arr.shape[1]).astype(np.int32)
                    ty = (v * tex_arr.shape[0]).astype(np.int32)
                    base_rgb = tex_arr[ty, tx, :3].astype(np.float32) / 255.0
                else:
                    base_rgb = np.array(mat.base_color[:3], dtype=np.float32)[None, :]

                em = np.array(pose.orb_emissive if mat.extras.get("is_orb") else mat.emissive, dtype=np.float32)
                rgb = np.clip(base_rgb * shade[:, None] + em[None, :], 0.0, 1.0)
                sub_c = color_buf[min_y : max_y + 1, min_x : max_x + 1]
                sub_c[mask, :3] = (rgb * 255.0).astype(np.uint8)
                sub_c[mask, 3] = 255

    return Image.fromarray(color_buf, "RGBA")


def main() -> None:
    glb = ROOT / "assets" / "reimu.glb"
    out_dir = ROOT / "assets" / "previews"
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = [
        ("front_idle", (0.0, 0.96, 2.75), AgentMood.IDLE, 0.0),
        ("three_quarter_working", (1.25, 1.05, 2.45), AgentMood.WORKING, 0.4),
        ("happy", (-0.55, 1.02, 2.65), AgentMood.HAPPY, 0.2),
        ("back_bow", (0.0, 1.05, -2.75), AgentMood.IDLE, 0.0),
    ]
    sheet = Image.new("RGBA", (360 * 2, 440 * 2))
    for idx, (name, eye, mood, dt) in enumerate(shots):
        im = render_glb_software(glb, 360, 440, eye=eye, mood=mood, t_step=dt)
        sheet.paste(im, ((idx % 2) * 360, (idx // 2) * 440))
    out_path = out_dir / "reimu_preview_sheet.png"
    sheet.save(out_path)
    print(f"Saved preview sheet: {out_path}")


if __name__ == "__main__":
    main()
