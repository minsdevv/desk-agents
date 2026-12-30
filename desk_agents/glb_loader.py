"""Pure-Python + numpy glTF 2.0 binary (.glb) loader.

Parses meshes, smooth normals, UVs, PBR materials, embedded PNG/JPEG textures,
and hierarchical node transforms into GPU-ready numpy arrays with zero external
3D library bloat.
"""

from __future__ import annotations

import io
import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

_COMPONENT_DTYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}

_TYPE_COUNTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT4": 16,
}


@dataclass
class Material:
    name: str
    base_color: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    emissive: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    roughness: float = 0.8
    metallic: float = 0.0
    texture_index: Optional[int] = None
    double_sided: bool = False
    extras: dict = field(default_factory=dict)


@dataclass
class Primitive:
    positions: np.ndarray  # (N, 3) float32
    normals: np.ndarray    # (N, 3) float32
    uvs: np.ndarray        # (N, 2) float32
    indices: np.ndarray    # (M,) uint32
    material_index: int


@dataclass
class Mesh:
    name: str
    primitives: List[Primitive]


@dataclass
class Node:
    index: int
    name: str
    mesh_index: Optional[int] = None
    translation: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=np.float32))
    rotation: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32))
    scale: np.ndarray = field(default_factory=lambda: np.ones(3, dtype=np.float32))
    matrix: Optional[np.ndarray] = None
    children: List[int] = field(default_factory=list)


@dataclass
class TextureImage:
    name: str
    width: int
    height: int
    rgba_bytes: bytes


@dataclass
class GlbScene:
    nodes: List[Node]
    root_nodes: List[int]
    meshes: List[Mesh]
    materials: List[Material]
    textures: List[TextureImage]
    extras: dict = field(default_factory=dict)

    def node_by_name(self, name: str) -> Optional[Node]:
        for n in self.nodes:
            if n.name == name:
                return n
        return None


def mat4_identity() -> np.ndarray:
    return np.eye(4, dtype=np.float32)


def mat4_translate(tx: float, ty: float, tz: float) -> np.ndarray:
    m = np.eye(4, dtype=np.float32)
    m[0, 3], m[1, 3], m[2, 3] = tx, ty, tz
    return m


def mat4_scale(sx: float, sy: float, sz: float) -> np.ndarray:
    m = np.eye(4, dtype=np.float32)
    m[0, 0], m[1, 1], m[2, 2] = sx, sy, sz
    return m


def mat4_from_quat(q: np.ndarray) -> np.ndarray:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-8:
        return np.eye(4, dtype=np.float32)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0.0],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0.0],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float32)


def mat4_rotate_euler_xyz(rx_deg: float, ry_deg: float, rz_deg: float) -> np.ndarray:
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    mx = np.array([[1, 0, 0, 0], [0, cx, -sx, 0], [0, sx, cx, 0], [0, 0, 0, 1]], dtype=np.float32)
    my = np.array([[cy, 0, sy, 0], [0, 1, 0, 0], [-sy, 0, cy, 0], [0, 0, 0, 1]], dtype=np.float32)
    mz = np.array([[cz, -sz, 0, 0], [sz, cz, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float32)
    return mz @ my @ mx


def mat4_perspective(fovy_deg: float, aspect: float, znear: float, zfar: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fovy_deg) * 0.5)
    m = np.zeros((4, 4), dtype=np.float32)
    m[0, 0] = f / max(aspect, 1e-4)
    m[1, 1] = f
    m[2, 2] = (zfar + znear) / (znear - zfar)
    m[2, 3] = (2.0 * zfar * znear) / (znear - zfar)
    m[3, 2] = -1.0
    return m


def mat4_look_at(eye: Tuple[float, float, float], target: Tuple[float, float, float], up=(0.0, 1.0, 0.0)) -> np.ndarray:
    e = np.array(eye, dtype=np.float32)
    t = np.array(target, dtype=np.float32)
    u = np.array(up, dtype=np.float32)
    f = t - e
    f /= max(float(np.linalg.norm(f)), 1e-6)
    s = np.cross(f, u)
    s /= max(float(np.linalg.norm(s)), 1e-6)
    u2 = np.cross(s, f)
    m = np.eye(4, dtype=np.float32)
    m[0, :3] = s
    m[1, :3] = u2
    m[2, :3] = -f
    m[0, 3] = -float(np.dot(s, e))
    m[1, 3] = -float(np.dot(u2, e))
    m[2, 3] = float(np.dot(f, e))
    return m


def _read_accessor(gltf: dict, bin_data: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = _COMPONENT_DTYPES[acc["componentType"]]
    num_comp = _TYPE_COUNTS[acc["type"]]
    count = acc["count"]
    offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride")
    elem_bytes = np.dtype(dtype).itemsize * num_comp
    if not stride or stride == elem_bytes:
        arr = np.frombuffer(bin_data, dtype=dtype, count=count * num_comp, offset=offset)
        return arr.reshape((count, num_comp)) if num_comp > 1 else arr.copy()
    # Strided read
    out = np.empty((count, num_comp) if num_comp > 1 else (count,), dtype=dtype)
    for i in range(count):
        pos = offset + i * stride
        vals = np.frombuffer(bin_data, dtype=dtype, count=num_comp, offset=pos)
        out[i] = vals if num_comp > 1 else vals[0]
    return out


def load_glb(path: str | Path) -> GlbScene:
    raw = Path(path).read_bytes()
    if len(raw) < 12:
        raise ValueError("File too short to be a valid GLB")
    magic, version, length = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f"Invalid GLB header: magic={hex(magic)} version={version}")

    offset = 12
    gltf: Optional[dict] = None
    bin_data = b""
    while offset + 8 <= min(len(raw), length):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        offset += 8
        chunk = raw[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == 0x4E4F534A:  # JSON
            gltf = json.loads(chunk.decode("utf-8"))
        elif chunk_type == 0x004E4942:  # BIN
            bin_data = chunk
    if gltf is None:
        raise ValueError("GLB missing JSON chunk")

    # Decode embedded images referenced by textures
    textures: List[TextureImage] = []
    images_json = gltf.get("images", [])
    for tex in gltf.get("textures", []):
        src = tex.get("source")
        if src is None or src >= len(images_json):
            continue
        img_info = images_json[src]
        bv = gltf["bufferViews"][img_info["bufferView"]]
        start = bv.get("byteOffset", 0)
        end = start + bv["byteLength"]
        pil_img = Image.open(io.BytesIO(bin_data[start:end])).convert("RGBA")
        textures.append(
            TextureImage(
                name=img_info.get("name", f"tex_{len(textures)}"),
                width=pil_img.width,
                height=pil_img.height,
                rgba_bytes=pil_img.tobytes(),
            )
        )

    materials: List[Material] = []
    for m in gltf.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        bc = tuple(float(x) for x in pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0]))
        em = tuple(float(x) for x in m.get("emissiveFactor", [0.0, 0.0, 0.0]))
        tex_ref = pbr.get("baseColorTexture", {})
        materials.append(
            Material(
                name=m.get("name", f"mat_{len(materials)}"),
                base_color=(bc[0], bc[1], bc[2], bc[3]),
                emissive=(em[0], em[1], em[2]),
                roughness=float(pbr.get("roughnessFactor", 0.8)),
                metallic=float(pbr.get("metallicFactor", 0.0)),
                texture_index=tex_ref.get("index"),
                double_sided=bool(m.get("doubleSided", False)),
                extras=dict(m.get("extras", {})),
            )
        )
    if not materials:
        materials.append(Material(name="default"))

    meshes: List[Mesh] = []
    for m in gltf.get("meshes", []):
        prims: List[Primitive] = []
        for p in m.get("primitives", []):
            attrs = p.get("attributes", {})
            pos = _read_accessor(gltf, bin_data, attrs["POSITION"]).astype(np.float32)
            if "indices" in p:
                idx = _read_accessor(gltf, bin_data, p["indices"]).astype(np.uint32).reshape(-1)
            else:
                idx = np.arange(len(pos), dtype=np.uint32)
            if "NORMAL" in attrs:
                nrm = _read_accessor(gltf, bin_data, attrs["NORMAL"]).astype(np.float32)
            else:
                nrm = np.zeros_like(pos)
                tris = idx.reshape(-1, 3)
                fn = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
                for k in range(3):
                    np.add.at(nrm, tris[:, k], fn)
                nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-6)
            if "TEXCOORD_0" in attrs:
                uv = _read_accessor(gltf, bin_data, attrs["TEXCOORD_0"]).astype(np.float32)
            else:
                uv = np.zeros((len(pos), 2), dtype=np.float32)
            prims.append(
                Primitive(
                    positions=pos,
                    normals=nrm,
                    uvs=uv,
                    indices=idx,
                    material_index=int(p.get("material", 0)),
                )
            )
        meshes.append(Mesh(name=m.get("name", f"mesh_{len(meshes)}"), primitives=prims))

    nodes: List[Node] = []
    for idx_n, n in enumerate(gltf.get("nodes", [])):
        mat = None
        if "matrix" in n:
            mat = np.array(n["matrix"], dtype=np.float32).reshape((4, 4)).T
        nodes.append(
            Node(
                index=idx_n,
                name=n.get("name", f"node_{idx_n}"),
                mesh_index=n.get("mesh"),
                translation=np.array(n.get("translation", [0.0, 0.0, 0.0]), dtype=np.float32),
                rotation=np.array(n.get("rotation", [0.0, 0.0, 0.0, 1.0]), dtype=np.float32),
                scale=np.array(n.get("scale", [1.0, 1.0, 1.0]), dtype=np.float32),
                matrix=mat,
                children=list(n.get("children", [])),
            )
        )

    scene_idx = gltf.get("scene", 0)
    scenes = gltf.get("scenes", [])
    root_nodes = list(scenes[scene_idx].get("nodes", [])) if scenes else list(range(len(nodes)))

    return GlbScene(
        nodes=nodes,
        root_nodes=root_nodes,
        meshes=meshes,
        materials=materials,
        textures=textures,
        extras=dict(gltf.get("asset", {}).get("extras", {})),
    )


def compute_world_matrices(
    scene: GlbScene,
    overrides: Optional[Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]]] = None,
) -> Dict[int, np.ndarray]:
    """Compute world transform matrix for every node.

    `overrides` maps node.name -> (delta_translation, delta_euler_deg_xyz, scale_mult).
    """
    overrides = overrides or {}
    world: Dict[int, np.ndarray] = {}

    def walk(node_idx: int, parent_m: np.ndarray) -> None:
        node = scene.nodes[node_idx]
        if node.matrix is not None:
            local = node.matrix.copy()
        else:
            t = node.translation
            s = node.scale
            local = mat4_translate(t[0], t[1], t[2]) @ mat4_from_quat(node.rotation) @ mat4_scale(s[0], s[1], s[2])

        if node.name in overrides:
            dt, dr, ds = overrides[node.name]
            mod = (
                mat4_translate(dt[0], dt[1], dt[2])
                @ mat4_rotate_euler_xyz(dr[0], dr[1], dr[2])
                @ mat4_scale(ds[0], ds[1], ds[2])
            )
            local = local @ mod

        w = parent_m @ local
        world[node_idx] = w
        for child_idx in node.children:
            walk(child_idx, w)

    identity = mat4_identity()
    for r in scene.root_nodes:
        walk(r, identity)
    return world
