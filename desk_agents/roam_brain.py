"""Ultra-lightweight trainable screen-aware roaming AI (~2.5 KB pure-Python MLP).

ZERO numpy / PIL runtime dependencies (saves ~20-30 MB RAM on low-memory Linux machines!):
  1. Observes Hyprland window geometry directly over AF_UNIX (~0.5ms for 2 calls)
  2. Optional tiny P6 PPM screenshot glance (`grim -s 0.05 -t ppm -`) parsed in pure stdlib
  3. Scores candidate desktop spots (empty corners, sparse margins, window titlebar perches)
     with a 2-layer MLP (10 -> 16 ReLU -> 1, 193 params, ~0.08 ms pure Python inference)
  4. Learns online via SGD from user feedback (dragged away -> -1.0; kept/petted -> +1.0)
"""

from __future__ import annotations

import json
import math
import random
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from desk_agents.config import STATE_DIR
from desk_agents.hypr_ipc import get_cursor_pos, hypr_json

BRAIN_WEIGHTS_PATH = STATE_DIR / "roam_brain.json"
BRAIN_LOG_PATH = STATE_DIR / "roam_feedback.jsonl"

FEATURE_DIM = 10
HIDDEN_DIM = 16
TOP_BAR_SAFE_Y = 46  # Keep clear of Quickshell / Waybar top status bar


@dataclass
class CandidateSpot:
    margin_right: float
    margin_bottom: float
    kind: str  # "corner", "edge", "perch", "open"
    features: List[float]  # length FEATURE_DIM
    score: float = 0.0


@dataclass
class ScreenSnapshot:
    width: int
    height: int
    windows: List[Tuple[int, int, int, int, bool]] = field(default_factory=list)  # (x, y, w, h, is_active)
    cursor: Tuple[int, int] = (0, 0)
    busy_grid: Optional[List[List[float]]] = None  # 4x6 in [0, 1]
    luma_grid: Optional[List[List[float]]] = None  # 4x6 in [0, 1]
    reserved_top: int = TOP_BAR_SAFE_Y
    fullscreen: bool = False  # True if active workspace currently has a fullscreen window
    workspace: Optional[int] = None
    origin: Tuple[int, int] = (0, 0)


def _linspace(start: float, stop: float, count: int) -> List[float]:
    if count <= 1:
        return [start]
    step = (stop - start) / (count - 1)
    return [start + i * step for i in range(count)]


def _rect_overlap_ratio(
    ax0: float, ay0: float, ax1: float, ay1: float,
    bx0: float, by0: float, bx1: float, by1: float,
) -> float:
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    area = max(1.0, (ax1 - ax0) * (ay1 - ay0))
    return min(1.0, (iw * ih) / area)


def _vis_box(
    char_w: int,
    char_h: int,
    vis_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[float, float, float, float]:
    """Return visible sprite (left, top, right, bottom) inside the padded canvas."""
    if vis_bounds is not None:
        vl, vt, vr, vb = vis_bounds
        return float(vl), float(vt), float(vr), float(vb)
    return char_w * 0.14, char_h * 0.18, char_w * 0.86, max(char_h * 0.5, char_h - 4.0)


def content_overlap_ratio(
    snap: ScreenSnapshot,
    char_w: int,
    char_h: int,
    margin_right: float,
    margin_bottom: float,
    active_only: bool = True,
    vis_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> float:
    """Fraction [0..1] of visible companion silhouette overlapping window reading/coding interiors.

    Protects left-aligned code/text while allowing neat perching on top borders and
    tucking cleanly into sparse right-hand margins and screen corners.
    """
    W, H = max(320, snap.width), max(240, snap.height)
    vl, vt, vr, vb = _vis_box(char_w, char_h, vis_bounds)
    win_x = W - margin_right - char_w
    win_y = H - margin_bottom - char_h
    sx0 = win_x + vl
    sy0 = win_y + vt
    sx1 = win_x + vr
    sy1 = win_y + vb

    worst = 0.0
    for wx, wy, ww, wh, is_act in snap.windows:
        if active_only and not is_act:
            continue
        pad_l = min(22.0, ww * 0.04)
        pad_r = min(115.0, ww * 0.14) if ww >= 650 else min(24.0, ww * 0.06)
        pad_t = min(48.0, wh * 0.12)
        pad_b = min(56.0, wh * 0.10) if wh >= 550 else min(18.0, wh * 0.06)
        cx0 = wx + pad_l
        cy0 = wy + pad_t
        cx1 = wx + ww - pad_r
        cy1 = wy + wh - pad_b
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        ov = _rect_overlap_ratio(sx0, sy0, sx1, sy1, cx0, cy0, cx1, cy1)
        if ov > worst:
            worst = ov
    return worst


def is_blocking_content(
    snap: ScreenSnapshot,
    char_w: int,
    char_h: int,
    margin_right: float,
    margin_bottom: float,
    vis_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> bool:
    """Return True when companion is blocking active OR side-by-side visible window content."""
    if content_overlap_ratio(snap, char_w, char_h, margin_right, margin_bottom, active_only=True, vis_bounds=vis_bounds) > 0.16:
        return True
    if content_overlap_ratio(snap, char_w, char_h, margin_right, margin_bottom, active_only=False, vis_bounds=vis_bounds) > 0.22:
        return True
    return False


def _parse_ppm_busy_luma(raw_ppm: bytes) -> Tuple[Optional[List[List[float]]], Optional[List[List[float]]]]:
    """Pure-Python P6 binary PPM parser computing a 4x6 edge-busyness & luminance map (0 deps!)."""
    if not raw_ppm.startswith(b"P6"):
        return None, None
    i = 2
    n = len(raw_ppm)
    tokens: List[int] = []
    while len(tokens) < 3 and i < n:
        c = raw_ppm[i]
        if c in (9, 10, 13, 32):
            i += 1
        elif c == 35:  # '#' comment
            while i < n and raw_ppm[i] != 10:
                i += 1
        else:
            j = i
            while j < n and raw_ppm[j] not in (9, 10, 13, 32, 35):
                j += 1
            tokens.append(int(raw_ppm[i:j]))
            i = j
    if len(tokens) < 3 or i >= n:
        return None, None
    # Skip single whitespace byte after maxval
    i += 1
    w, h, maxval = tokens[0], tokens[1], max(1, tokens[2])
    if w < 6 or h < 4 or i + w * h * 3 > n:
        return None, None

    # Downsample luminance onto a 48x27 grid via fast nearest-stride sampling
    tw, th = min(48, w), min(27, h)
    inv = 1.0 / (maxval * 3.0)
    lum = [[0.0] * tw for _ in range(th)]
    for ry in range(th):
        sy = (ry * h) // th
        row_off = i + sy * w * 3
        row = lum[ry]
        for rx in range(tw):
            sx = (rx * w) // tw
            p = row_off + sx * 3
            row[rx] = (raw_ppm[p] + raw_ppm[p + 1] + raw_ppm[p + 2]) * inv

    busy = [[0.0] * 6 for _ in range(4)]
    luma = [[0.0] * 6 for _ in range(4)]
    for gr in range(4):
        y0, y1 = (gr * th) // 4, max(((gr + 1) * th) // 4, (gr * th) // 4 + 1)
        for gc in range(6):
            x0, x1 = (gc * tw) // 6, max(((gc + 1) * tw) // 6, (gc * tw) // 6 + 1)
            e_sum = 0.0
            l_sum = 0.0
            cnt = 0
            for y in range(y0, y1):
                py = max(0, y - 1)
                for x in range(x0, x1):
                    px = max(0, x - 1)
                    v = lum[y][x]
                    edge = min(1.0, (abs(v - lum[y][px]) + abs(v - lum[py][x])) * 3.5)
                    e_sum += edge
                    l_sum += v
                    cnt += 1
            busy[gr][gc] = e_sum / max(1, cnt)
            luma[gr][gc] = l_sum / max(1, cnt)
    return busy, luma


def capture_screen_snapshot(use_screenshot: bool = True, include_cursor: bool = True, monitor_origin=None) -> ScreenSnapshot:
    """Fast (~0.5ms for 2 IPC calls + optional pure-Python grim glance) Hyprland snapshot."""
    mon_w, mon_h = 1920, 1080
    active_ws = None
    reserved_top = TOP_BAR_SAFE_Y
    has_fullscreen = False
    windows: List[Tuple[int, int, int, int, bool]] = []
    cursor = (mon_w // 2, mon_h // 2)

    mons = hypr_json("monitors")
    ox, oy = 0, 0
    output = None
    if isinstance(mons, list) and mons:
        mon = next((m for m in mons if (m.get("x", 0), m.get("y", 0)) == monitor_origin), mons[0])
        ox, oy = mon.get("x", 0), mon.get("y", 0)
        output = mon.get("name")
        scale = mon.get("scale") or 1
        mon_w, mon_h = round(mon.get("width", 1920)/scale), round(mon.get("height", 1080)/scale)
        if mon.get("transform", 0) % 2:
            mon_w, mon_h = mon_h, mon_w
        reserved_top = int((mon.get("reserved") or [0, TOP_BAR_SAFE_Y])[1])
        ws = mon.get("activeWorkspace")
        if isinstance(ws, dict):
            active_ws = ws.get("id")

    clients = hypr_json("clients")
    if isinstance(clients, list):
        for cl in clients:
            if not cl.get("mapped") or cl.get("hidden"):
                continue
            ws_obj = cl.get("workspace")
            if active_ws is not None and isinstance(ws_obj, dict) and ws_obj.get("id") != active_ws:
                continue
            # Hyprland internal mode: 1 maximized, 2 fullscreen. fullscreenClient
            # is what the app sees and may be spoofed without changing the layout.
            if cl.get("fullscreen") in (2, 3):
                has_fullscreen = True
            at = cl.get("at") or [0, 0]
            sz = cl.get("size") or [0, 0]
            if sz[0] > 60 and sz[1] > 40:
                is_active = (cl.get("focusHistoryID") == 0)
                windows.append((int(at[0])-ox, int(at[1])-oy, int(sz[0]), int(sz[1]), is_active))

    if include_cursor:
        cpos = get_cursor_pos()
        if cpos is not None:
            cursor = (cpos[0]-ox, cpos[1]-oy)

    busy_grid = None
    luma_grid = None
    if use_screenshot:
        try:
            raw_ppm = subprocess.check_output(
                ["grim", *(["-o", output] if output else []), "-s", "0.05", "-t", "ppm", "-"],
                timeout=1.2,
                stderr=subprocess.DEVNULL,
            )
            busy_grid, luma_grid = _parse_ppm_busy_luma(raw_ppm)
        except Exception:
            pass

    return ScreenSnapshot(
        width=mon_w,
        height=mon_h,
        windows=windows,
        cursor=cursor,
        busy_grid=busy_grid,
        luma_grid=luma_grid,
        fullscreen=has_fullscreen,
        reserved_top=reserved_top,
        workspace=active_ws, origin=(ox, oy),
    )


def build_candidates(
    snap: ScreenSnapshot,
    char_w: int,
    char_h: int,
    cur_mr: float,
    cur_mb: float,
    roam_area: str = "screen",
    vis_bounds: Optional[Tuple[int, int, int, int]] = None,
    grounded_only: bool = False,
) -> List[CandidateSpot]:
    """Generate candidate desktop spots (grid + margins + window titlebar perches) with 10-D features."""
    W, H = max(320, snap.width), max(240, snap.height)
    vl, vt, vr, vb = _vis_box(char_w, char_h, vis_bounds)
    vis_w = max(24.0, vr - vl)
    vis_h = max(24.0, vb - vt)
    # Center of visible silhouette inside canvas
    vis_cx_off = (vl + vr) * 0.5
    vis_cy_off = (vt + vb) * 0.5

    cur_x = W - cur_mr - char_w + vis_cx_off
    cur_y = H - cur_mb - char_h + vis_cy_off
    diag = math.hypot(W, H)

    # Margin limits anchored to visible silhouette so upper screen & edges are fully reachable!
    top_pad = 10.0 if vis_bounds is not None else float(TOP_BAR_SAFE_Y)
    min_mr = 8.0 - (char_w - vr)
    max_mr = float(W) - 8.0 - (char_w - vl)
    min_mb = 8.0 - (char_h - vb)
    max_mb = float(H) - top_pad - (char_h - vt)

    x_lo = vis_w * 0.5 + 8.0
    x_hi = max(x_lo + 1.0, W - vis_w * 0.5 - 8.0)
    y_lo = top_pad + vis_h * 0.5
    y_hi = max(y_lo + 1.0, H - vis_h * 0.5 - 8.0)

    raw_spots: List[Tuple[float, float, str]] = []  # (vis_center_x, vis_center_y, kind)

    if roam_area == "edge" or grounded_only:
        # Solid ground floor & corners across full monitor width
        for gx in _linspace(x_lo, x_hi, 9):
            kind = "corner" if (gx < W * 0.14 or gx > W * 0.86) else "edge"
            raw_spots.append((gx, float(y_hi), kind))
        # When Gravity physics is ON in full-screen mode, ALSO include physical Hyprland window tops!
        if grounded_only and roam_area == "screen":
            for wx, wy, ww, _wh, _is_act in snap.windows:
                if ww >= 90 and (top_pad + vis_h + 6.0) <= wy <= (H - 20.0):
                    for frac in (0.18, 0.50, 0.82):
                        px = max(x_lo, min(x_hi, wx + ww * frac))
                        py = float(wy) - vis_h * 0.5
                        raw_spots.append((float(px), float(py), "perch"))
    else:
        xs = _linspace(x_lo, x_hi, 6)
        ys = _linspace(y_lo, y_hi, 4)
        for ri, cy in enumerate(ys):
            for ci, cx in enumerate(xs):
                if (ri in (0, 3)) and (ci in (0, 5)):
                    kind = "corner"
                elif ri == 3:
                    kind = "edge"
                else:
                    kind = "open"
                raw_spots.append((cx, cy, kind))

        # Dedicated uncluttered edge/corner spots along left/right/top/bottom margins
        for gy in (y_lo, H * 0.5, y_hi):
            raw_spots.append((float(x_lo), float(gy), "edge"))
            raw_spots.append((float(x_hi), float(gy), "edge"))

        # Hyprland window top-edge perches & unobtrusive bottom-corner tuck spots
        for wx, wy, ww, wh, _is_act in snap.windows:
            if wy >= top_pad + 4.0:
                for frac in (0.16, 0.84):
                    px = max(x_lo, min(x_hi, wx + ww * frac))
                    # Rest visible feet cleanly on/near the top window border!
                    py = max(y_lo, wy - vis_h * 0.42)
                    raw_spots.append((float(px), float(py), "perch"))
            for frac in (0.06, 0.94):
                px = max(x_lo, min(x_hi, wx + ww * frac))
                py = min(y_hi, wy + wh - vis_h * 0.45)
                if py > H * 0.82:
                    raw_spots.append((float(px), float(py), "corner"))

    candidates: List[CandidateSpot] = []
    for cx, cy, kind in raw_spots:
        mr = max(min_mr, min(max_mr, W - cx - (char_w - vis_cx_off)))
        mb = max(min_mb, min(max_mb, H - cy - (char_h - vis_cy_off)))

        is_corner = 1.0 if kind == "corner" else 0.0
        is_bottom = 1.0 if (mb - min_mb) < 55.0 else 0.0
        is_top = 1.0 if cy < H * 0.24 else 0.0
        is_perch = 1.0 if kind == "perch" else 0.0

        overlap_active = content_overlap_ratio(snap, char_w, char_h, mr, mb, active_only=True, vis_bounds=vis_bounds)
        overlap_any = content_overlap_ratio(snap, char_w, char_h, mr, mb, active_only=False, vis_bounds=vis_bounds)

        gc = max(0, min(5, int((cx / W) * 6)))
        gr = max(0, min(3, int((cy / H) * 4)))
        busy = float(snap.busy_grid[gr][gc]) if snap.busy_grid is not None else 0.35
        luma = float(snap.luma_grid[gr][gc]) if snap.luma_grid is not None else 0.25

        dist_cursor = min(1.0, math.hypot(cx - snap.cursor[0], cy - snap.cursor[1]) / max(diag * 0.45, 1.0))
        dist_self = min(1.0, math.hypot(cx - cur_x, cy - cur_y) / max(diag * 0.55, 1.0))

        feat = [
            is_corner,
            is_bottom,
            is_top,
            is_perch,
            overlap_active,
            overlap_any,
            busy,
            dist_cursor,
            dist_self,
            1.0 - abs(luma - 0.22),
        ]
        candidates.append(CandidateSpot(margin_right=mr, margin_bottom=mb, kind=kind, features=feat))
    return candidates


def compute_perimeter_control(
    start_mr: float,
    start_mb: float,
    target_mr: float,
    target_mb: float,
    snap: Optional[ScreenSnapshot],
    char_w: int,
    char_h: int,
    vis_bounds: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[float, float]:
    """Choose a smooth quadratic Bezier control point that hugs screen edges/seams instead of cutting across text."""
    mid_mr = (start_mr + target_mr) * 0.5
    mid_mb = (start_mb + target_mb) * 0.5
    dist = math.hypot(target_mr - start_mr, target_mb - start_mb)
    if snap is None or dist < 60.0:
        # Short gentle upward arc
        return mid_mr, mid_mb + min(65.0, max(14.0, dist * 0.16))

    W, H = max(320, snap.width), max(240, snap.height)
    vl, vt, vr, vb = _vis_box(char_w, char_h, vis_bounds)
    top_pad = 10.0 if vis_bounds is not None else float(TOP_BAR_SAFE_Y)
    min_mr = 8.0 - (char_w - vr)
    max_mr = float(W) - 8.0 - (char_w - vl)
    min_mb = 8.0 - (char_h - vb)
    max_mb = float(H) - top_pad - (char_h - vt)

    # Candidate control waypoints: direct gentle arc vs perimeter corner bends (L-paths softened by Bezier)
    options = [
        (mid_mr, min(max_mb, mid_mb + min(75.0, dist * 0.16))),
        (target_mr, start_mb),  # horizontal-first perimeter bend
        (start_mr, target_mb),  # vertical-first perimeter bend
        (min_mr, mid_mb),       # hug far-right uncluttered margin
        (mid_mr, min_mb),       # hug bottom edge
        (mid_mr, max_mb),       # hug top edge
    ]
    best_ctrl = options[0]
    best_cost = 1e9
    for cmr, cmb in options:
        cmr = max(min_mr, min(max_mr, cmr))
        cmb = max(min_mb, min(max_mb, cmb))
        # Sample 3 interior points along the quadratic Bezier curve to score text overlap + path stretch
        ov_sum = 0.0
        for u in (0.25, 0.5, 0.75):
            om = 1.0 - u
            pmr = om * om * start_mr + 2.0 * om * u * cmr + u * u * target_mr
            pmb = om * om * start_mb + 2.0 * om * u * cmb + u * u * target_mb
            ov_sum += content_overlap_ratio(snap, char_w, char_h, pmr, pmb, active_only=False, vis_bounds=vis_bounds)
        detour = (math.hypot(cmr - start_mr, cmb - start_mb) + math.hypot(target_mr - cmr, target_mb - cmb)) / max(dist, 1.0)
        cost = ov_sum * 2.4 + (detour - 1.0) * 0.45
        if cost < best_cost:
            best_cost = cost
            best_ctrl = (cmr, cmb)
    return best_ctrl


class RoamBrain:
    """Tiny 2-layer MLP (10 -> 16 ReLU -> 1, 193 params) in pure Python (~2.5 KB JSON)."""

    def __init__(self, weights_path: Path = BRAIN_WEIGHTS_PATH) -> None:
        self.weights_path = weights_path
        self.updates: int = 0
        self.last_scan_ts: float = 0.0
        self.last_spot: Optional[CandidateSpot] = None
        # w1: HIDDEN_DIM x FEATURE_DIM, b1: HIDDEN_DIM, w2: HIDDEN_DIM, b2: float
        self.w1: List[List[float]] = [[0.0] * FEATURE_DIM for _ in range(HIDDEN_DIM)]
        self.b1: List[float] = [0.0] * HIDDEN_DIM
        self.w2: List[float] = [0.0] * HIDDEN_DIM
        self.b2: float = 0.0
        if not self.load():
            self.pretrain_synthetic(epochs=140)
            self.save()

    def load(self) -> bool:
        if not self.weights_path.is_file():
            return False
        try:
            d = json.loads(self.weights_path.read_text(encoding="utf-8"))
            w1 = d.get("w1")
            b1 = d.get("b1")
            w2 = d.get("w2")
            if (
                isinstance(w1, list) and len(w1) == HIDDEN_DIM and len(w1[0]) == FEATURE_DIM
                and isinstance(b1, list) and len(b1) == HIDDEN_DIM
                and isinstance(w2, list) and len(w2) == HIDDEN_DIM
            ):
                self.w1 = [[float(v) for v in row] for row in w1]
                self.b1 = [float(v) for v in b1]
                self.w2 = [float(v) for v in w2]
                self.b2 = float(d.get("b2", 0.0))
                self.updates = int(d.get("updates", 0))
                return True
        except Exception:
            return False
        return False

    def save(self) -> None:
        self.weights_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "w1": [[round(v, 5) for v in row] for row in self.w1],
            "b1": [round(v, 5) for v in self.b1],
            "w2": [round(v, 5) for v in self.w2],
            "b2": round(self.b2, 5),
            "updates": self.updates,
        }
        self.weights_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    def forward_one(self, feat: Sequence[float]) -> Tuple[float, List[float]]:
        h = [0.0] * HIDDEN_DIM
        out = self.b2
        w1 = self.w1
        b1 = self.b1
        w2 = self.w2
        for j in range(HIDDEN_DIM):
            row = w1[j]
            s = b1[j]
            for k in range(FEATURE_DIM):
                s += row[k] * feat[k]
            if s > 0.0:
                h[j] = s
                out += s * w2[j]
        return out, h

    def forward(self, xs: Sequence[Sequence[float]]) -> Tuple[List[float], List[List[float]]]:
        scores: List[float] = []
        hiddens: List[List[float]] = []
        for feat in xs:
            out, h = self.forward_one(feat)
            scores.append(out)
            hiddens.append(h)
        return scores, hiddens

    def score_features(self, feat: Sequence[float]) -> float:
        out, _ = self.forward_one(feat)
        return out

    def train_step(self, xs: Sequence[Sequence[float]], ys: Sequence[float], lr: float = 0.03) -> float:
        n = max(1, len(xs))
        inv_n = 2.0 / n
        dw1 = [[0.0] * FEATURE_DIM for _ in range(HIDDEN_DIM)]
        db1 = [0.0] * HIDDEN_DIM
        dw2 = [0.0] * HIDDEN_DIM
        db2 = 0.0
        sq_err = 0.0

        for feat, target in zip(xs, ys):
            pred, h = self.forward_one(feat)
            err = pred - target
            sq_err += err * err
            d_out = inv_n * err
            db2 += d_out
            for j in range(HIDDEN_DIM):
                hj = h[j]
                if hj > 0.0:
                    dw2[j] += hj * d_out
                    dh = d_out * self.w2[j]
                    db1[j] += dh
                    row = dw1[j]
                    for k in range(FEATURE_DIM):
                        row[k] += dh * feat[k]

        for j in range(HIDDEN_DIM):
            self.w2[j] -= lr * (dw2[j] + 1e-3 * self.w2[j])
            self.b1[j] -= lr * db1[j]
            row = self.w1[j]
            drow = dw1[j]
            for k in range(FEATURE_DIM):
                row[k] -= lr * (drow[k] + 1e-3 * row[k])
        self.b2 -= lr * db2
        return sq_err / n

    def pretrain_synthetic(self, epochs: int = 140, seed: int = 42) -> float:
        """Pre-train on smart desktop etiquette priors in pure Python (~40ms once)."""
        rng = random.Random(seed)
        self.w1 = [[rng.gauss(0.0, 0.35) for _ in range(FEATURE_DIM)] for _ in range(HIDDEN_DIM)]
        self.b1 = [0.0] * HIDDEN_DIM
        self.w2 = [rng.gauss(0.0, 0.35) for _ in range(HIDDEN_DIM)]
        self.b2 = 0.0

        xs: List[List[float]] = []
        ys: List[float] = []
        for _ in range(384):
            f0 = 1.0 if rng.random() < 0.25 else 0.0
            f1 = 1.0 if rng.random() < 0.35 else 0.0
            f2 = 1.0 if rng.random() < 0.20 else 0.0
            f3 = 1.0 if rng.random() < 0.22 else 0.0
            f4 = 1.0 if rng.random() < 0.35 else 0.0
            f5 = max(f4, 1.0 if rng.random() < 0.45 else 0.0)
            f6 = rng.random()
            f7 = rng.random()
            f8 = rng.random()
            f9 = rng.uniform(0.3, 1.0)
            y = (
                + 0.48 * f0
                + 0.28 * f1
                + 0.60 * f3
                - 1.45 * f4
                - 0.35 * f5
                - 0.65 * f6
                + 0.35 * min(f7, 0.7)
                + 0.30 * math.sin(f8 * math.pi)
                + 0.10 * f9
            )
            xs.append([f0, f1, f2, f3, f4, f5, f6, f7, f8, f9])
            ys.append(max(-1.4, min(1.2, y)))

        loss = 0.0
        for _ in range(epochs):
            loss = self.train_step(xs, ys, lr=0.04)
        return loss

    def record_feedback(self, feat: Sequence[float], reward: float) -> float:
        """Online learning update from user feedback (+1.0 kept/petted, -1.0 dragged away)."""
        f_list = [float(v) for v in feat]
        loss = self.train_step([f_list], [float(reward)], lr=0.05)
        self.updates += 1
        self.save()
        try:
            BRAIN_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(BRAIN_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.time(), "reward": reward, "feat": f_list}) + "\n")
        except Exception:
            pass
        return loss

    def choose_spot(
        self,
        char_w: int,
        char_h: int,
        cur_mr: float,
        cur_mb: float,
        roam_area: str = "screen",
        use_screenshot: bool = True,
        temperature: float = 0.18,
        snap: Optional[ScreenSnapshot] = None,
        prefer_nearby: bool = False,
        vis_bounds: Optional[Tuple[int, int, int, int]] = None,
        grounded_only: bool = False,
    ) -> Optional[CandidateSpot]:
        """Observe screen, score all candidates with pure-Python MLP, and sample a top spot."""
        if snap is None:
            snap = capture_screen_snapshot(use_screenshot=use_screenshot)
        cands = build_candidates(
            snap, char_w, char_h, cur_mr, cur_mb,
            roam_area=roam_area, vis_bounds=vis_bounds, grounded_only=grounded_only,
        )
        if not cands:
            return None
        scores, _ = self.forward([c.features for c in cands])
        for i, c in enumerate(cands):
            s = scores[i]
            if c.features[4] > 0.16:
                s -= 1.3 * c.features[4]
            if c.features[5] > 0.16:
                s -= 0.95 * c.features[5]
            if prefer_nearby:
                s -= 0.35 * c.features[8]
            scores[i] = s
            c.score = s

        if prefer_nearby:
            best_idx = max(range(len(scores)), key=lambda idx: scores[idx])
            chosen = cands[best_idx]
        else:
            order = sorted(range(len(scores)), key=lambda idx: scores[idx], reverse=True)[:4]
            top_max = scores[order[0]]
            temp = max(temperature, 0.05)
            weights = [math.exp((scores[idx] - top_max) / temp) for idx in order]
            chosen_idx = random.choices(order, weights=weights, k=1)[0]
            chosen = cands[chosen_idx]
        self.last_scan_ts = time.time()
        self.last_spot = chosen
        return chosen

    def info(self) -> Dict[str, object]:
        size_kb = round(self.weights_path.stat().st_size / 1024.0, 2) if self.weights_path.is_file() else 0.0
        return {
            "weights_path": str(self.weights_path),
            "weights_kb": size_kb,
            "params": FEATURE_DIM * HIDDEN_DIM + HIDDEN_DIM + HIDDEN_DIM + 1,
            "backend": "pure-python (zero numpy)",
            "online_updates": self.updates,
            "last_scan_age_s": round(time.time() - self.last_scan_ts, 1) if self.last_scan_ts else None,
            "last_spot": (
                {
                    "kind": self.last_spot.kind,
                    "margin_right": round(self.last_spot.margin_right),
                    "margin_bottom": round(self.last_spot.margin_bottom),
                    "score": round(self.last_spot.score, 3),
                }
                if self.last_spot
                else None
            ),
        }
