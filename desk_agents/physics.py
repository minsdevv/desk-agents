"""Lightweight 2D rigid-body desktop physics engine for Desk Agents companions.

Zero external dependencies — pure Python math running at ~30 Hz ONLY while airborne,
bouncing, or sliding, then going completely idle (0.00% CPU) once settled.

Features:
  - Rolling-window cursor throw/fling velocity estimation on drag release
  - Real gravity, air drag, ground friction, and 4-wall screen rebounds
  - Hyprland window-top platform landing & loss-of-support fall detection
  - Zero-G air-glide mode when gravity is disabled (gentle drop stays put; fast flick glides & bounces!)
  - Impact events ("floor", "wall_left", "wall_right", "ceiling", "platform") driving elastic squash-stretch
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional, Sequence, Tuple

# (wx, wy, ww, wh, is_active) matching ScreenSnapshot.windows
WindowRect = Tuple[int, int, int, int, bool]


@dataclass
class PhysicsImpact:
    kind: str  # "floor", "platform", "wall_left", "wall_right", "ceiling"
    speed: float  # impact speed in px/s (positive)
    strength: float  # normalized [0.25 .. 1.35] for squash-stretch & particles


@dataclass
class PhysicsStepResult:
    margin_right: float
    margin_bottom: float
    active: bool
    settled: bool
    grounded: bool
    on_platform: bool
    impacts: List[PhysicsImpact] = field(default_factory=list)


class DragVelocityTracker:
    """Short rolling cursor velocity estimator (filters 1-frame Wayland release jitter)."""

    def __init__(self, window_sec: float = 0.085, max_speed: float = 2100.0) -> None:
        self.window_sec = window_sec
        self.max_speed = max_speed
        self._samples: Deque[Tuple[float, float, float]] = deque(maxlen=10)

    def reset(self) -> None:
        self._samples.clear()

    def push(self, ts: float, x: float, y: float) -> None:
        self._samples.append((ts, float(x), float(y)))
        cutoff = ts - self.window_sec
        while len(self._samples) > 2 and self._samples[0][0] < cutoff:
            self._samples.popleft()

    def velocity(self, now: float) -> Tuple[float, float]:
        """Return screen-space velocity (vx, vy) in px/s, or (0, 0) if user paused before release."""
        if len(self._samples) < 2:
            return 0.0, 0.0
        t_end, x_end, y_end = self._samples[-1]
        # If user stopped moving mouse >90ms before releasing, treat as gentle drop (no accidental throw!)
        if (now - t_end) > 0.095:
            return 0.0, 0.0
        # Pick oldest sample within rolling window for smooth, jitter-free throw direction
        t_start, x_start, y_start = self._samples[0]
        dt = t_end - t_start
        if dt < 0.008 or math.hypot(x_end - x_start, y_end - y_start) < 14:
            return 0.0, 0.0
        vx = (x_end - x_start) / dt
        vy = (y_end - y_start) / dt
        spd = math.hypot(vx, vy)
        if spd > self.max_speed:
            scale = self.max_speed / spd
            vx *= scale
            vy *= scale
        return vx, vy


class CompanionPhysics:
    """2D projectile, wall-bounce, friction & Hyprland window-platform physics for one companion."""

    GRAVITY: float = 1650.0           # px/s^2 downward
    AIR_DRAG_GRAV: float = 0.42       # 1/s gentle air resistance while falling
    AIR_DRAG_FLOAT: float = 2.55      # 1/s smooth zero-G glide deceleration
    GROUND_FRICTION: float = 7.2      # 1/s horizontal ground slide deceleration
    BOUNCE_FLOOR: float = 0.48        # vertical restitution on monitor floor
    BOUNCE_PLATFORM: float = 0.44     # vertical restitution on Hyprland window tops
    BOUNCE_WALL: float = 0.62         # horizontal restitution on left/right screen edges
    BOUNCE_WALL_FLOAT: float = 0.68   # extra-playful wall rebound in zero-G float mode
    BOUNCE_CEIL: float = 0.45         # vertical restitution on top screen edge
    MIN_BOUNCE_VY: float = 175.0      # below this vertical speed -> settle on surface
    SETTLE_VX: float = 22.0           # below this horizontal speed -> stop sliding
    FLICK_THRESHOLD_FLOAT: float = 145.0  # minimum flick speed to glide in gravity-off mode

    def __init__(self) -> None:
        self.vx: float = 0.0          # screen-space px/s (+ right)
        self.vy: float = 0.0          # screen-space px/s (+ down)
        self.active: bool = False     # True while airborne, bouncing, or sliding
        self.grounded: bool = True
        self.on_platform: bool = False
        self.platform_rect: Optional[Tuple[int, int, int]] = None  # (wx, wy, ww)

    def stop(self) -> None:
        self.vx = 0.0
        self.vy = 0.0
        self.active = False

    def launch(self, vx: float, vy: float, gravity_enabled: bool = True) -> bool:
        """Launch companion with screen-space velocity (vx, vy). Returns True if physics became active."""
        self.vx = max(-2200.0, min(2200.0, float(vx)))
        self.vy = max(-2200.0, min(2200.0, float(vy)))
        if gravity_enabled:
            self.active = True
            self.grounded = False
            self.on_platform = False
            self.platform_rect = None
            return True
        # In Zero-G Float mode, only glide if user actually flicked/tossed it!
        if math.hypot(self.vx, self.vy) >= self.FLICK_THRESHOLD_FLOAT:
            self.active = True
            self.grounded = False
            self.on_platform = False
            self.platform_rect = None
            return True
        self.stop()
        return False

    def start_fall(self, vx: float = 0.0, vy: float = 0.0) -> None:
        self.vx = float(vx)
        self.vy = float(vy)
        self.active = True
        self.grounded = False
        self.on_platform = False
        self.platform_rect = None

    @staticmethod
    def _margin_to_vis_pos(
        mr: float,
        mb: float,
        mon_w: int,
        mon_h: int,
        char_w: int,
        char_h: int,
        vis_bounds: Tuple[int, int, int, int],
    ) -> Tuple[float, float, float, float]:
        vl, vt, vr, vb = vis_bounds
        vis_w = max(20.0, float(vr - vl))
        vis_h = max(20.0, float(vb - vt))
        x = float(mon_w) - mr - float(char_w) + float(vl)
        y = float(mon_h) - mb - float(char_h) + float(vt)
        return x, y, vis_w, vis_h

    @staticmethod
    def _vis_pos_to_margin(
        x: float,
        y: float,
        mon_w: int,
        mon_h: int,
        char_w: int,
        char_h: int,
        vis_bounds: Tuple[int, int, int, int],
    ) -> Tuple[float, float]:
        vl, vt, _vr, _vb = vis_bounds
        mr = float(mon_w) - x - float(char_w - vl)
        mb = float(mon_h) - y - float(char_h - vt)
        return mr, mb

    @staticmethod
    def _usable_platforms(
        windows: Sequence[WindowRect],
        vis_h: float,
        top_pad: float,
        floor_y: float,
    ) -> List[Tuple[int, int, int]]:
        """Filter Hyprland windows that have enough vertical clearance above their top edge to stand on."""
        min_wy = top_pad + vis_h + 6.0
        max_wy = floor_y - 14.0
        out: List[Tuple[int, int, int]] = []
        for wx, wy, ww, _wh, _act in windows:
            if ww >= 90 and min_wy <= wy <= max_wy:
                out.append((int(wx), int(wy), int(ww)))
        # Highest platform first so swept landing hits the topmost ledge cleanly
        out.sort(key=lambda r: r[1])
        return out

    def has_support(
        self,
        mr: float,
        mb: float,
        mon_w: int,
        mon_h: int,
        char_w: int,
        char_h: int,
        vis_bounds: Tuple[int, int, int, int],
        windows: Sequence[WindowRect],
        top_pad: float = 4.0,
        edge_pad: float = 4.0,
    ) -> Tuple[bool, Optional[Tuple[int, int, int]]]:
        """Check whether companion's visible feet rest on the monitor floor OR a Hyprland window top."""
        x, y, vis_w, vis_h = self._margin_to_vis_pos(mr, mb, mon_w, mon_h, char_w, char_h, vis_bounds)
        feet_y = y + vis_h
        floor_y = float(mon_h) - edge_pad
        if feet_y >= floor_y - 8.0:
            self.grounded = True
            self.on_platform = False
            self.platform_rect = None
            return True, None

        cx = x + vis_w * 0.5
        for wx, wy, ww in self._usable_platforms(windows, vis_h, top_pad, floor_y):
            if (wx + 6.0) <= cx <= (wx + ww - 6.0) and abs(feet_y - wy) <= 9.0:
                self.grounded = True
                self.on_platform = True
                self.platform_rect = (wx, wy, ww)
                return True, (wx, wy, ww)

        self.grounded = False
        self.on_platform = False
        self.platform_rect = None
        return False, None

    def step(
        self,
        dt: float,
        mr: float,
        mb: float,
        mon_w: int,
        mon_h: int,
        char_w: int,
        char_h: int,
        vis_bounds: Tuple[int, int, int, int],
        windows: Sequence[WindowRect],
        gravity_enabled: bool = True,
        top_pad: float = 4.0,
        edge_pad: float = 4.0,
    ) -> PhysicsStepResult:
        """Advance 2D rigid-body simulation by *dt* seconds (with safe substepping)."""
        if not self.active:
            return PhysicsStepResult(
                margin_right=mr,
                margin_bottom=mb,
                active=False,
                settled=False,
                grounded=self.grounded,
                on_platform=self.on_platform,
            )

        dt = max(0.0, min(float(dt), 0.06))
        if dt <= 0.0:
            return PhysicsStepResult(
                margin_right=mr,
                margin_bottom=mb,
                active=True,
                settled=False,
                grounded=self.grounded,
                on_platform=self.on_platform,
            )

        x, y, vis_w, vis_h = self._margin_to_vis_pos(mr, mb, mon_w, mon_h, char_w, char_h, vis_bounds)
        min_x = edge_pad
        max_x = max(min_x, float(mon_w) - edge_pad - vis_w)
        min_y = top_pad
        floor_y = float(mon_h) - edge_pad
        max_y = max(min_y, floor_y - vis_h)
        platforms = self._usable_platforms(windows, vis_h, top_pad, floor_y) if gravity_enabled else []

        impacts: List[PhysicsImpact] = []
        substeps = 2 if dt > 0.022 else 1
        sub_dt = dt / substeps

        for _ in range(substeps):
            prev_y = y

            if gravity_enabled:
                if not self.grounded:
                    self.vy += self.GRAVITY * sub_dt
                    drag = math.exp(-self.AIR_DRAG_GRAV * sub_dt)
                    self.vx *= drag
                    self.vy *= drag
                else:
                    # Sliding smoothly on floor or window ledge with friction
                    self.vx *= math.exp(-self.GROUND_FRICTION * sub_dt)
                    self.vy = 0.0
                    # Check if we slid off our current window platform!
                    if self.on_platform and self.platform_rect is not None:
                        pwx, _pwy, pww = self.platform_rect
                        cx = x + vis_w * 0.5
                        if cx < pwx + 6.0 or cx > pwx + pww - 6.0:
                            self.grounded = False
                            self.on_platform = False
                            self.platform_rect = None
            else:
                # Zero-G float glide: smooth isotropic air drag
                drag = math.exp(-self.AIR_DRAG_FLOAT * sub_dt)
                self.vx *= drag
                self.vy *= drag

            x += self.vx * sub_dt
            y += self.vy * sub_dt

            # 1. Left & right screen walls
            wall_rest = self.BOUNCE_WALL if gravity_enabled else self.BOUNCE_WALL_FLOAT
            if x < min_x:
                spd = abs(self.vx)
                x = min_x
                self.vx = spd * wall_rest
                if spd > 120.0:
                    impacts.append(PhysicsImpact("wall_left", spd, min(1.35, max(0.35, spd / 900.0))))
            elif x > max_x:
                spd = abs(self.vx)
                x = max_x
                self.vx = -spd * wall_rest
                if spd > 120.0:
                    impacts.append(PhysicsImpact("wall_right", spd, min(1.35, max(0.35, spd / 900.0))))

            # 2. Top screen ceiling
            if y < min_y:
                spd = abs(self.vy)
                y = min_y
                self.vy = spd * (self.BOUNCE_CEIL if gravity_enabled else wall_rest)
                if spd > 120.0:
                    impacts.append(PhysicsImpact("ceiling", spd, min(1.25, max(0.35, spd / 900.0))))

            # 3. Hyprland window-top platforms (swept collision while descending!)
            landed_plat = False
            if gravity_enabled and self.vy > 0.0 and platforms:
                prev_feet = prev_y + vis_h
                new_feet = y + vis_h
                cx = x + vis_w * 0.5
                for wx, wy, ww in platforms:
                    if (wx + 8.0) <= cx <= (wx + ww - 8.0) and prev_feet <= (wy + 10.0) and new_feet >= wy:
                        spd = self.vy
                        y = float(wy) - vis_h
                        if spd >= self.MIN_BOUNCE_VY:
                            self.vy = -spd * self.BOUNCE_PLATFORM
                            self.vx *= 0.84
                            self.grounded = False
                            self.on_platform = False
                            self.platform_rect = None
                            impacts.append(PhysicsImpact("platform", spd, min(1.30, max(0.35, spd / 850.0))))
                        else:
                            self.vy = 0.0
                            self.grounded = True
                            self.on_platform = True
                            self.platform_rect = (wx, wy, ww)
                            if spd > 55.0:
                                impacts.append(PhysicsImpact("platform", spd, min(0.65, max(0.25, spd / 400.0))))
                        landed_plat = True
                        break

            # 4. Monitor bottom floor
            if not landed_plat and y >= max_y:
                spd = abs(self.vy)
                y = max_y
                if gravity_enabled:
                    if self.vy > self.MIN_BOUNCE_VY:
                        self.vy = -self.vy * self.BOUNCE_FLOOR
                        self.vx *= 0.82
                        self.grounded = False
                        self.on_platform = False
                        self.platform_rect = None
                        impacts.append(PhysicsImpact("floor", spd, min(1.35, max(0.35, spd / 850.0))))
                    else:
                        self.vy = 0.0
                        self.grounded = True
                        self.on_platform = False
                        self.platform_rect = None
                        if spd > 55.0:
                            impacts.append(PhysicsImpact("floor", spd, min(0.65, max(0.25, spd / 400.0))))
                else:
                    self.vy = -spd * wall_rest
                    if spd > 120.0:
                        impacts.append(PhysicsImpact("floor", spd, min(1.20, max(0.35, spd / 900.0))))

        # Determine if rigid body has cleanly settled -> stop physics tick so idle CPU returns to 0%!
        settled = False
        if gravity_enabled:
            if self.grounded and abs(self.vx) < self.SETTLE_VX and abs(self.vy) < 1.0:
                self.vx = 0.0
                self.vy = 0.0
                self.active = False
                settled = True
        else:
            if math.hypot(self.vx, self.vy) < self.SETTLE_VX:
                self.vx = 0.0
                self.vy = 0.0
                self.active = False
                settled = True

        new_mr, new_mb = self._vis_pos_to_margin(x, y, mon_w, mon_h, char_w, char_h, vis_bounds)
        return PhysicsStepResult(
            margin_right=new_mr,
            margin_bottom=new_mb,
            active=self.active,
            settled=settled,
            grounded=self.grounded,
            on_platform=self.on_platform,
            impacts=impacts,
        )
