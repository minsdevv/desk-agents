"""Native OpenGL 3.3 Core / GLES 3.0 anime cel-shaded .glb renderer via libepoxy.

Zero PyOpenGL / Chromium / WebKit bloat: binds directly to GTK3's Gtk.GLArea
hardware context on Hyprland Wayland using ctypes + libepoxy.so.0 + numpy.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from desk_agents.animations import PoseFrame
from desk_agents.glb_loader import GlbScene, compute_world_matrices, mat4_look_at, mat4_perspective

# OpenGL constants
GL_DEPTH_TEST = 0x0B71
GL_CULL_FACE = 0x0B44
GL_BLEND = 0x0BE2
GL_FRONT = 0x0404
GL_BACK = 0x0405
GL_CCW = 0x0901
GL_LEQUAL = 0x0203
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_COLOR_BUFFER_BIT = 0x00004000
GL_DEPTH_BUFFER_BIT = 0x00000100
GL_ARRAY_BUFFER = 0x8892
GL_ELEMENT_ARRAY_BUFFER = 0x8893
GL_STATIC_DRAW = 0x88E4
GL_FLOAT = 0x1406
GL_UNSIGNED_INT = 0x1405
GL_UNSIGNED_BYTE = 0x1401
GL_TRIANGLES = 0x0004
GL_VERTEX_SHADER = 0x8B31
GL_FRAGMENT_SHADER = 0x8B30
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82
GL_TEXTURE_2D = 0x0DE1
GL_TEXTURE0 = 0x84C0
GL_RGBA = 0x1908
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_LINEAR = 0x2601
GL_LINEAR_MIPMAP_LINEAR = 0x2703
GL_CLAMP_TO_EDGE = 0x812F
GL_VERSION = 0x1F02
GL_FALSE = 0
GL_TRUE = 1


def _load_gl_lib() -> Tuple[ctypes.CDLL, str]:
    # Prefer libGL / libGLESv2 (export standard gl* symbols directly); fall back to libepoxy (epoxy_gl*)
    for name in ("GL", "GLESv2"):
        found = ctypes.util.find_library(name)
        if found:
            lib = ctypes.CDLL(found)
            if hasattr(lib, "glCreateShader") and hasattr(lib, "glGenVertexArrays"):
                return lib, ""
    found_ep = ctypes.util.find_library("epoxy")
    if found_ep:
        return ctypes.CDLL(found_ep), "epoxy_"
    return ctypes.CDLL("libGL.so.1"), ""


class _GLBindings:
    def __init__(self) -> None:
        lib, prefix = _load_gl_lib()
        self.lib = lib
        c_uint = ctypes.c_uint
        c_int = ctypes.c_int
        c_float = ctypes.c_float
        c_void_p = ctypes.c_void_p
        c_char_p = ctypes.c_char_p
        c_size_p = ctypes.c_ssize_t

        def bind(name: str, argtypes: list, restype=None):
            sym_name = f"{prefix}{name}"
            if prefix == "epoxy_":
                # libepoxy exports function pointer globals (`extern PFN... epoxy_glFoo`)!
                # Calling via libGL/libGLESv2 directly is preferred above; fallback derefs fn ptr.
                fn_type = ctypes.CFUNCTYPE(restype, *argtypes)
                fn_ptr = ctypes.c_void_p.in_dll(lib, sym_name)
                fn = fn_type(fn_ptr.value)
            else:
                fn = getattr(lib, sym_name)
                fn.argtypes = argtypes
                fn.restype = restype
            setattr(self, name, fn)

        bind("glGetString", [c_uint], c_char_p)
        bind("glViewport", [c_int, c_int, c_int, c_int])
        bind("glClearColor", [c_float, c_float, c_float, c_float])
        bind("glClear", [c_uint])
        bind("glEnable", [c_uint])
        bind("glDisable", [c_uint])
        bind("glCullFace", [c_uint])
        bind("glFrontFace", [c_uint])
        bind("glDepthFunc", [c_uint])
        bind("glBlendFunc", [c_uint, c_uint])

        bind("glCreateShader", [c_uint], c_uint)
        bind("glShaderSource", [c_uint, c_int, ctypes.POINTER(c_char_p), ctypes.POINTER(c_int)])
        bind("glCompileShader", [c_uint])
        bind("glGetShaderiv", [c_uint, c_uint, ctypes.POINTER(c_int)])
        bind("glGetShaderInfoLog", [c_uint, c_int, ctypes.POINTER(c_int), c_char_p])
        bind("glDeleteShader", [c_uint])

        bind("glCreateProgram", [], c_uint)
        bind("glAttachShader", [c_uint, c_uint])
        bind("glLinkProgram", [c_uint])
        bind("glGetProgramiv", [c_uint, c_uint, ctypes.POINTER(c_int)])
        bind("glGetProgramInfoLog", [c_uint, c_int, ctypes.POINTER(c_int), c_char_p])
        bind("glUseProgram", [c_uint])
        bind("glDeleteProgram", [c_uint])
        bind("glGetUniformLocation", [c_uint, c_char_p], c_int)

        bind("glUniformMatrix4fv", [c_int, c_int, ctypes.c_ubyte, ctypes.POINTER(c_float)])
        bind("glUniformMatrix3fv", [c_int, c_int, ctypes.c_ubyte, ctypes.POINTER(c_float)])
        bind("glUniform4f", [c_int, c_float, c_float, c_float, c_float])
        bind("glUniform3f", [c_int, c_float, c_float, c_float])
        bind("glUniform2f", [c_int, c_float, c_float])
        bind("glUniform1i", [c_int, c_int])
        bind("glUniform1f", [c_int, c_float])

        bind("glGenVertexArrays", [c_int, ctypes.POINTER(c_uint)])
        bind("glBindVertexArray", [c_uint])
        bind("glDeleteVertexArrays", [c_int, ctypes.POINTER(c_uint)])
        bind("glGenBuffers", [c_int, ctypes.POINTER(c_uint)])
        bind("glBindBuffer", [c_uint, c_uint])
        bind("glBufferData", [c_uint, c_size_p, c_void_p, c_uint])
        bind("glDeleteBuffers", [c_int, ctypes.POINTER(c_uint)])
        bind("glEnableVertexAttribArray", [c_uint])
        bind("glVertexAttribPointer", [c_uint, c_int, c_uint, ctypes.c_ubyte, c_int, c_void_p])

        bind("glGenTextures", [c_int, ctypes.POINTER(c_uint)])
        bind("glBindTexture", [c_uint, c_uint])
        bind("glTexImage2D", [c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p])
        bind("glTexParameteri", [c_uint, c_uint, c_int])
        bind("glGenerateMipmap", [c_uint])
        bind("glActiveTexture", [c_uint])
        bind("glDeleteTextures", [c_int, ctypes.POINTER(c_uint)])

        bind("glDrawElements", [c_uint, c_int, c_uint, c_void_p])


# ---------------------------------------------------------------------------
# Anime Cel-Shading & Inverted-Hull Outline GLSL shaders (ES 3.0 & Core 3.3)
# ---------------------------------------------------------------------------

_TOON_VS_BODY = """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec2 aUv;

uniform mat4 uMVP;
uniform mat4 uModel;
uniform mat3 uNormalMat;
uniform vec2 uUvOffset;

out vec3 vNormal;
out vec3 vWorldPos;
out vec2 vUv;

void main() {
    vec4 wp = uModel * vec4(aPos, 1.0);
    vWorldPos = wp.xyz;
    vNormal = normalize(uNormalMat * aNormal);
    vUv = aUv + uUvOffset;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

_TOON_FS_BODY = """
in vec3 vNormal;
in vec3 vWorldPos;
in vec2 vUv;

uniform sampler2D uTex;
uniform int uHasTex;
uniform int uIsFace;
uniform vec4 uBaseColor;
uniform vec3 uEmissive;
uniform vec3 uLightDir;
uniform vec3 uCameraPos;
uniform vec3 uRimColor;

out vec4 FragColor;

void main() {
    vec4 albedo = uBaseColor;
    if (uHasTex == 1) {
        albedo *= texture(uTex, vUv);
    }
    if (albedo.a < 0.05) {
        discard;
    }

    vec3 N = normalize(vNormal);
    if (!gl_FrontFacing) {
        N = -N;
    }
    vec3 L = normalize(uLightDir);
    vec3 V = normalize(uCameraPos - vWorldPos);
    float ndotl = dot(N, L);

    vec3 lit;
    if (uIsFace == 1) {
        // Keep anime face clean, bright, and evenly shaded with subtle chin warmth
        float faceBand = smoothstep(-0.28, -0.04, ndotl);
        lit = albedo.rgb * mix(vec3(0.92, 0.86, 0.88), vec3(1.02, 1.01, 1.00), faceBand);
    } else {
        // Crisp 3-tone anime cel ramp with warm shadow tint
        float hi = smoothstep(0.24, 0.30, ndotl);
        float mid = smoothstep(-0.18, -0.10, ndotl);
        vec3 shadowCol = vec3(0.66, 0.59, 0.68);
        vec3 midCol = vec3(0.89, 0.86, 0.89);
        vec3 hiCol = vec3(1.04, 1.02, 1.00);
        vec3 shade = mix(shadowCol, midCol, mid);
        shade = mix(shade, hiCol, hi);
        lit = albedo.rgb * shade;

        // Soft anime Fresnel rim light
        float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0) * smoothstep(-0.3, 0.5, ndotl);
        lit += uRimColor * rim * 0.42;
    }

    lit += uEmissive;
    FragColor = vec4(clamp(lit, 0.0, 1.0), albedo.a);
}
"""

_OUTLINE_VS_BODY = """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;

uniform mat4 uMVP;
uniform float uOutlineWidth;

void main() {
    vec3 extruded = aPos + normalize(aNormal) * uOutlineWidth;
    gl_Position = uMVP * vec4(extruded, 1.0);
}
"""

_OUTLINE_FS_BODY = """
uniform vec4 uOutlineColor;
out vec4 FragColor;

void main() {
    FragColor = uOutlineColor;
}
"""


@dataclass
class _GpuPrimitive:
    vao: int
    vbo: int
    ebo: int
    index_count: int
    material_index: int


class ReimuGLRenderer:
    """Manages GPU buffers, textures, cel/outline shaders, and renders GlbScene."""

    def __init__(self, scene: GlbScene) -> None:
        self.scene = scene
        self.gl: Optional[_GLBindings] = None
        self.toon_prog: int = 0
        self.outline_prog: int = 0
        self.gpu_meshes: List[List[_GpuPrimitive]] = []
        self.gpu_textures: List[int] = []
        self._u_toon: Dict[str, int] = {}
        self._u_outline: Dict[str, int] = {}
        self.initialized: bool = False

    def _compile_shader(self, stype: int, src: str) -> int:
        gl = self.gl
        assert gl is not None
        sid = gl.glCreateShader(stype)
        raw = src.encode("utf-8")
        c_str = ctypes.c_char_p(raw)
        c_len = ctypes.c_int(len(raw))
        gl.glShaderSource(sid, 1, ctypes.byref(c_str), ctypes.byref(c_len))
        gl.glCompileShader(sid)
        ok = ctypes.c_int(0)
        gl.glGetShaderiv(sid, GL_COMPILE_STATUS, ctypes.byref(ok))
        if not ok.value:
            buf = ctypes.create_string_buffer(2048)
            gl.glGetShaderInfoLog(sid, 2048, None, buf)
            raise RuntimeError(f"GLSL compile failed: {buf.value.decode('utf-8', errors='replace')}")
        return sid

    def _link_program(self, vs_src: str, fs_src: str) -> int:
        gl = self.gl
        assert gl is not None
        vs = self._compile_shader(GL_VERTEX_SHADER, vs_src)
        fs = self._compile_shader(GL_FRAGMENT_SHADER, fs_src)
        prog = gl.glCreateProgram()
        gl.glAttachShader(prog, vs)
        gl.glAttachShader(prog, fs)
        gl.glLinkProgram(prog)
        gl.glDeleteShader(vs)
        gl.glDeleteShader(fs)
        ok = ctypes.c_int(0)
        gl.glGetProgramiv(prog, GL_LINK_STATUS, ctypes.byref(ok))
        if not ok.value:
            buf = ctypes.create_string_buffer(2048)
            gl.glGetProgramInfoLog(prog, 2048, None, buf)
            raise RuntimeError(f"GLSL link failed: {buf.value.decode('utf-8', errors='replace')}")
        return prog

    def init_gl(self) -> None:
        if self.initialized:
            return
        self.gl = _GLBindings()
        gl = self.gl

        ver_bytes = gl.glGetString(GL_VERSION)
        ver_str = ver_bytes.decode("utf-8", errors="replace") if ver_bytes else ""
        is_es = "OpenGL ES" in ver_str
        header = "#version 300 es\nprecision highp float;\n" if is_es else "#version 330 core\n"

        self.toon_prog = self._link_program(header + _TOON_VS_BODY, header + _TOON_FS_BODY)
        self.outline_prog = self._link_program(header + _OUTLINE_VS_BODY, header + _OUTLINE_FS_BODY)

        for name in ("uMVP", "uModel", "uNormalMat", "uUvOffset", "uTex", "uHasTex", "uIsFace", "uBaseColor", "uEmissive", "uLightDir", "uCameraPos", "uRimColor"):
            self._u_toon[name] = gl.glGetUniformLocation(self.toon_prog, name.encode("ascii"))
        for name in ("uMVP", "uOutlineWidth", "uOutlineColor"):
            self._u_outline[name] = gl.glGetUniformLocation(self.outline_prog, name.encode("ascii"))

        # Upload textures
        self.gpu_textures.clear()
        for tex in self.scene.textures:
            tid = ctypes.c_uint(0)
            gl.glGenTextures(1, ctypes.byref(tid))
            gl.glBindTexture(GL_TEXTURE_2D, tid.value)
            gl.glTexImage2D(
                GL_TEXTURE_2D, 0, GL_RGBA, tex.width, tex.height, 0,
                GL_RGBA, GL_UNSIGNED_BYTE, tex.rgba_bytes,
            )
            gl.glGenerateMipmap(GL_TEXTURE_2D)
            gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
            gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            gl.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
            self.gpu_textures.append(tid.value)

        # Upload meshes as interleaved [pos(3), nrm(3), uv(2)] float32 buffers
        self.gpu_meshes.clear()
        for mesh in self.scene.meshes:
            prims_gpu: List[_GpuPrimitive] = []
            for prim in mesh.primitives:
                interleaved = np.hstack([prim.positions, prim.normals, prim.uvs]).astype(np.float32, copy=False)
                interleaved = np.ascontiguousarray(interleaved)
                indices = np.ascontiguousarray(prim.indices.astype(np.uint32))

                vao = ctypes.c_uint(0)
                vbo = ctypes.c_uint(0)
                ebo = ctypes.c_uint(0)
                gl.glGenVertexArrays(1, ctypes.byref(vao))
                gl.glGenBuffers(1, ctypes.byref(vbo))
                gl.glGenBuffers(1, ctypes.byref(ebo))

                gl.glBindVertexArray(vao.value)
                gl.glBindBuffer(GL_ARRAY_BUFFER, vbo.value)
                gl.glBufferData(GL_ARRAY_BUFFER, interleaved.nbytes, interleaved.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW)

                gl.glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ebo.value)
                gl.glBufferData(GL_ELEMENT_ARRAY_BUFFER, indices.nbytes, indices.ctypes.data_as(ctypes.c_void_p), GL_STATIC_DRAW)

                stride = 8 * 4
                gl.glEnableVertexAttribArray(0)
                gl.glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(0))
                gl.glEnableVertexAttribArray(1)
                gl.glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(3 * 4))
                gl.glEnableVertexAttribArray(2)
                gl.glVertexAttribPointer(2, 2, GL_FLOAT, GL_FALSE, stride, ctypes.c_void_p(6 * 4))

                gl.glBindVertexArray(0)
                prims_gpu.append(_GpuPrimitive(vao.value, vbo.value, ebo.value, len(indices), prim.material_index))
            self.gpu_meshes.append(prims_gpu)

        self.initialized = True

    def render(self, width: int, height: int, pose: PoseFrame) -> None:
        if not self.initialized or self.gl is None or width <= 0 or height <= 0:
            return
        gl = self.gl
        gl.glViewport(0, 0, width, height)
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        gl.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)

        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthFunc(GL_LEQUAL)
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        gl.glFrontFace(GL_CCW)

        eye = (0.0, 0.96, 2.75)
        target = (0.0, 0.88, 0.0)
        proj = mat4_perspective(36.0, width / float(height), 0.1, 20.0)
        view = mat4_look_at(eye, target)
        vp = proj @ view

        world_mats = compute_world_matrices(self.scene, pose.overrides)

        # Pass 1: Subtle warm-ink inverted-hull anime outline
        gl.glUseProgram(self.outline_prog)
        gl.glEnable(GL_CULL_FACE)
        gl.glCullFace(GL_FRONT)
        gl.glUniform4f(self._u_outline["uOutlineColor"], 0.15, 0.06, 0.08, 0.92)
        gl.glUniform1f(self._u_outline["uOutlineWidth"], 0.0085)

        for node in self.scene.nodes:
            if node.mesh_index is None:
                continue
            model = world_mats[node.index]
            if float(np.linalg.norm(model[:3, 0])) < 1e-3:
                continue
            mvp = np.ascontiguousarray((vp @ model).T, dtype=np.float32)  # OpenGL column-major
            gl.glUniformMatrix4fv(self._u_outline["uMVP"], 1, GL_FALSE, mvp.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            for gp in self.gpu_meshes[node.mesh_index]:
                mat = self.scene.materials[gp.material_index]
                # Skip outlines on conformal face overlay, double-sided thin planes, and ofuda
                if mat.extras.get("is_face_atlas") or mat.extras.get("is_ofuda") or mat.double_sided:
                    continue
                gl.glBindVertexArray(gp.vao)
                gl.glDrawElements(GL_TRIANGLES, gp.index_count, GL_UNSIGNED_INT, ctypes.c_void_p(0))

        # Pass 2: Cel-shaded anime color pass
        gl.glUseProgram(self.toon_prog)
        gl.glUniform3f(self._u_toon["uLightDir"], 0.42, 0.72, 0.65)
        gl.glUniform3f(self._u_toon["uCameraPos"], eye[0], eye[1], eye[2])
        # Rim light gently reflects Reimu's current mood aura
        r_em, g_em, b_em = pose.orb_emissive
        gl.glUniform3f(self._u_toon["uRimColor"], 0.65 + r_em, 0.50 + g_em, 0.55 + b_em)
        gl.glUniform1i(self._u_toon["uTex"], 0)
        gl.glActiveTexture(GL_TEXTURE0)

        for node in self.scene.nodes:
            if node.mesh_index is None:
                continue
            model = world_mats[node.index]
            if float(np.linalg.norm(model[:3, 0])) < 1e-3:
                continue
            mvp = np.ascontiguousarray((vp @ model).T, dtype=np.float32)
            model_col = np.ascontiguousarray(model.T, dtype=np.float32)
            nmat = np.ascontiguousarray(np.linalg.inv(model[:3, :3]), dtype=np.float32)  # inverse transpose in col-major = inv(M3)

            gl.glUniformMatrix4fv(self._u_toon["uMVP"], 1, GL_FALSE, mvp.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            gl.glUniformMatrix4fv(self._u_toon["uModel"], 1, GL_FALSE, model_col.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            gl.glUniformMatrix3fv(self._u_toon["uNormalMat"], 1, GL_FALSE, nmat.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))

            for gp in self.gpu_meshes[node.mesh_index]:
                mat = self.scene.materials[gp.material_index]
                if mat.double_sided:
                    gl.glDisable(GL_CULL_FACE)
                else:
                    gl.glEnable(GL_CULL_FACE)
                    gl.glCullFace(GL_BACK)

                is_face = bool(mat.extras.get("is_face_atlas"))
                is_orb = bool(mat.extras.get("is_orb"))
                gl.glUniform1i(self._u_toon["uIsFace"], 1 if is_face else 0)
                if is_face:
                    gl.glUniform2f(self._u_toon["uUvOffset"], pose.atlas_col * 0.25, pose.atlas_row * 0.5)
                else:
                    gl.glUniform2f(self._u_toon["uUvOffset"], 0.0, 0.0)

                if mat.texture_index is not None and mat.texture_index < len(self.gpu_textures):
                    gl.glBindTexture(GL_TEXTURE_2D, self.gpu_textures[mat.texture_index])
                    gl.glUniform1i(self._u_toon["uHasTex"], 1)
                else:
                    gl.glUniform1i(self._u_toon["uHasTex"], 0)

                r, g, b_c, a = mat.base_color
                gl.glUniform4f(self._u_toon["uBaseColor"], r, g, b_c, a)
                em = pose.orb_emissive if is_orb else mat.emissive
                gl.glUniform3f(self._u_toon["uEmissive"], em[0], em[1], em[2])

                gl.glBindVertexArray(gp.vao)
                gl.glDrawElements(GL_TRIANGLES, gp.index_count, GL_UNSIGNED_INT, ctypes.c_void_p(0))

        gl.glBindVertexArray(0)
        gl.glUseProgram(0)

    def cleanup(self) -> None:
        if not self.initialized or self.gl is None:
            return
        gl = self.gl
        for prims in self.gpu_meshes:
            for gp in prims:
                vao = ctypes.c_uint(gp.vao)
                vbo = ctypes.c_uint(gp.vbo)
                ebo = ctypes.c_uint(gp.ebo)
                gl.glDeleteVertexArrays(1, ctypes.byref(vao))
                gl.glDeleteBuffers(1, ctypes.byref(vbo))
                gl.glDeleteBuffers(1, ctypes.byref(ebo))
        if self.gpu_textures:
            arr = (ctypes.c_uint * len(self.gpu_textures))(*self.gpu_textures)
            gl.glDeleteTextures(len(self.gpu_textures), arr)
        if self.toon_prog:
            gl.glDeleteProgram(self.toon_prog)
        if self.outline_prog:
            gl.glDeleteProgram(self.outline_prog)
        self.initialized = False
