"""Interactive 2D Shimeji-style companion sprite renderer & physics engine (Cairo).

Features:
  - Crisp transparent RGBA 2D sprite rendering with squash-and-stretch breathing & bounce
  - Drag pendulum swing, optional gravity drop + bouncy landing, autonomous gentle roaming
  - Headpat detection (stroking cursor gently over character head -> blush + hearts!)
  - Live Cairo 2D particle system:
      * Reimu: orbiting Yin-Yang orbs, swirling Ofuda spell cards, hearts, sparkles, anger vein
      * Cirno: drifting 6-point snowflakes, frosty crystal aura, glowing ⑨ emblem, icy danmaku bursts
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cairo

from desk_agents.animations import AgentMood
from desk_agents.characters import CharacterSpec
from desk_agents.config import PROJECT_ROOT
from desk_agents.pixel_sprites import load_pixel_surfaces

SPRITES_ROOT = PROJECT_ROOT / "assets" / "sprites"

# Map AgentMood -> one of the 4 crisp sprite poses ("idle", "working", "happy", "annoyed")
MOOD_TO_POSE: Dict[AgentMood, str] = {
    AgentMood.IDLE: "idle",
    AgentMood.THINKING: "idle",
    AgentMood.WORKING: "working",
    AgentMood.APPROVAL: "working",
    AgentMood.TALKING: "idle",
    AgentMood.HAPPY: "happy",
    AgentMood.ANNOYED: "annoyed",
    AgentMood.DRAGGING: "annoyed",
    AgentMood.SLEEPY: "sleepy",
}


@dataclass
class Particle:
    kind: str  # "heart", "sparkle", "snow", "ofuda", "icicle", "nine", "vein"
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    size: float
    rot: float = 0.0
    vrot: float = 0.0
    color: Tuple[float, float, float] = (1.0, 1.0, 1.0)


def _pil_to_cairo_surface(path: Path) -> cairo.ImageSurface:
    from PIL import Image

    im = Image.open(path).convert("RGBA")
    w, h = im.size
    # Cairo ARGB32 on little-endian expects premultiplied BGRA bytes
    raw = im.tobytes("raw", "BGRA")
    arr = bytearray(raw)
    for i in range(0, len(arr), 4):
        a = arr[i + 3]
        if a < 255:
            arr[i] = (arr[i] * a) // 255
            arr[i + 1] = (arr[i + 1] * a) // 255
            arr[i + 2] = (arr[i + 2] * a) // 255
    return cairo.ImageSurface.create_for_data(arr, cairo.FORMAT_ARGB32, w, h, w * 4)


class SpriteCompanionEngine:
    """Per-character 2D animation, physics, headpat/poke interactivity & Cairo rendering."""

    def __init__(
        self,
        spec: CharacterSpec,
        canvas_w: int = 230,
        canvas_h: int = 250,
        style: str = "2d",
    ) -> None:
        self.spec = spec
        self.canvas_w = canvas_w
        self.canvas_h = canvas_h
        self.style: str = style

        # Load surfaces (2D chibi PNGs or crisp Claude-style retro pixel art)
        self.surfaces: Dict[str, cairo.ImageSurface] = {}
        self._scaled_cache: Dict[str, cairo.ImageSurface] = {}
        self._idle_bbox: Tuple[int, int, int, int] = (0, 0, 1, 1)
        self._shadow_cache: Optional[cairo.ImageSurface] = None
        self._shadow_cache_key: Tuple[int, int] = (0, 0)
        self.set_style(style)

        # Mood & timers
        self.mood: AgentMood = AgentMood.IDLE
        self.time: float = random.uniform(0.0, 10.0)
        self._transient_until: float = 0.0
        self._return_mood: AgentMood = AgentMood.IDLE

        # Transform & elastic spring squash-stretch physics
        self.window_walk = None
        self.facing_left: bool = False
        self.scale_x: float = 1.0
        self.scale_y: float = 1.0
        self._sx_vel: float = 0.0
        self._sy_vel: float = 0.0
        self.tilt_deg: float = 0.0
        self._tilt_vel: float = 0.0
        self.offset_y: float = 0.0

        # Drag pendulum & 2D rigid-body physics state (synced from CompanionPhysics in ui_2d)
        self.dragging: bool = False
        self.drag_vx: float = 0.0
        self.falling: bool = False
        self.fall_vy: float = 0.0
        self.physics_vx: float = 0.0
        self.physics_vy: float = 0.0
        self.gravity_mode: bool = True

        # Roaming autonomy (perimeter-guided quadratic Bezier + quintic smootherstep!)
        self.roam_enabled: bool = True
        self.roam_area: str = "screen"  # "screen" (X+Y full desktop) or "edge" (full-width horizontal)
        self.pinned: bool = False  # user pinned companion in place
        self.paused_for_menu: bool = False  # freeze movement completely while context menu is open!
        self.roam_vx: float = 0.0
        self.roam_vy: float = 0.0
        self._roam_timer: float = random.uniform(7.0, 15.0)
        self._roam_moving: bool = False

        # Smooth quintic-eased quadratic Bezier trajectory (hugs screen edges/seams!)
        self._wp_active: bool = False
        self._wp_start: Tuple[float, float] = (0.0, 0.0)
        self._wp_ctrl: Tuple[float, float] = (0.0, 0.0)
        self._wp_target: Tuple[float, float] = (0.0, 0.0)
        self._wp_elapsed: float = 0.0
        self._wp_duration: float = 1.0
        self._last_visual_key: Optional[Tuple[object, ...]] = None

        # Interactive gestures: poke counter & headpat detector
        self._poke_times: List[float] = []
        self._pat_accum: float = 0.0
        self._pat_last_x: Optional[float] = None
        self._pat_last_dir: int = 0
        self._pat_cooldown_until: float = 0.0

        # Mouse-tracking eyes, natural blink & auto-doze (Zzz after inactivity)
        self.eye_dx: int = 0  # -1, 0, +1 pixel shift toward cursor
        self.eye_dy: int = 0  # -1, 0, +1 pixel shift toward cursor
        self._next_blink: float = self.time + random.uniform(2.8, 5.4)
        self._blink_end: float = 0.0
        self.idle_seconds: float = 0.0
        self.doze_after_seconds: float = 180.0

        # Smooth translucency (dotfiles glass harmony + ghost-fade when gliding over content)
        self.base_opacity: float = 0.92
        self.hovered: bool = False
        self.ghost_fade: bool = False
        self._cur_opacity: float = 0.92

        # Live particles
        self.particles: List[Particle] = []
        self._particle_accum: float = 0.0

    def set_style(self, style: str) -> str:
        """Switch between '2d' (chibi PNG) and 'pixel' (Claude-style tiny pixel buddy)."""
        wanted = "pixel" if style == "pixel" else "2d"
        self.surfaces = {}
        if wanted == "2d":
            char_dir = SPRITES_ROOT / self.spec.id
            for pose in ("idle", "working", "happy", "annoyed"):
                p = char_dir / f"{pose}.png"
                if p.is_file():
                    self.surfaces[pose] = _pil_to_cairo_surface(p)
        if not self.surfaces:
            wanted = "pixel"
            self.surfaces = load_pixel_surfaces(self.spec.id)
        self.style = wanted
        self._rebuild_scaled_cache()
        return self.style

    def set_canvas_size(self, w: int, h: int) -> None:
        nw, nh = max(64, int(w)), max(64, int(h))
        if nw != self.canvas_w or nh != self.canvas_h:
            self.canvas_w = nw
            self.canvas_h = nh
            self._rebuild_scaled_cache()

    def ground_y(self, height: Optional[int] = None) -> float:
        """Baseline Y for feet & shadow with reserved bottom margin for tilt/shadow."""
        h = float(self.canvas_h if height is None else height)
        return h - max(12.0, round(h * 0.12))

    def _hop_scale(self) -> float:
        base_h = 152.0 if self.style == "pixel" else 280.0
        return max(0.45, min(1.45, self.canvas_h / base_h))

    def _rebuild_scaled_cache(self) -> None:
        """Pre-scale sprites to fit BOTH canvas width & height with guaranteed jump/tilt headroom."""
        self._scaled_cache.clear()
        self._shadow_cache = None
        self._shadow_cache_key = (0, 0)
        filt = cairo.FILTER_NEAREST if self.style == "pixel" else cairo.FILTER_BEST
        if self.style == "pixel":
            # Reserve generous side margin (1.18x landing squish + +-22deg tilt) & top headroom (-16px hops)
            max_w = max(24.0, self.canvas_w * 0.68)
            max_h = max(24.0, self.canvas_h * 0.60)
        else:
            max_w = max(32.0, self.canvas_w * 0.72)
            max_h = max(32.0, self.canvas_h * 0.68)

        for pose, src in self.surfaces.items():
            sw, sh = src.get_width(), src.get_height()
            if self.style == "pixel":
                # Integer pixel-block scaling: razor-sharp uniform pixels & zero horizontal/vertical overflow!
                px = max(2, int(math.floor(min(max_w / max(sw, 1), max_h / max(sh, 1)))))
                tw, th = sw * px, sh * px
            else:
                scale = min(max_w / max(sw, 1), max_h / max(sh, 1))
                tw = max(1, int(round(sw * scale)))
                th = max(1, int(round(sh * scale)))
            dst = cairo.ImageSurface(cairo.FORMAT_ARGB32, tw, th)
            cr = cairo.Context(dst)
            cr.scale(tw / max(sw, 1), th / max(sh, 1))
            cr.set_source_surface(src, 0, 0)
            cr.get_source().set_filter(filt)
            cr.paint()
            dst.flush()
            self._scaled_cache[pose] = dst

        # Measure actual non-transparent silhouette of the idle sprite for tight hitbox & bubble anchoring
        idle_surf = self._scaled_cache.get("idle") or next(iter(self._scaled_cache.values()), None)
        if idle_surf is not None:
            iw, ih = idle_surf.get_width(), idle_surf.get_height()
            stride = idle_surf.get_stride()
            buf = memoryview(idle_surf.get_data())
            min_x, min_y, max_x, max_y = iw, ih, -1, -1
            for y in range(ih):
                row_off = y * stride
                for x in range(iw):
                    if buf[row_off + x * 4 + 3] > 16:
                        if x < min_x:
                            min_x = x
                        if x > max_x:
                            max_x = x
                        if y < min_y:
                            min_y = y
                        if y > max_y:
                            max_y = y
            if max_x >= min_x and max_y >= min_y:
                self._idle_bbox = (min_x, min_y, max_x, max_y)
            else:
                self._idle_bbox = (0, 0, max(1, iw - 1), max(1, ih - 1))

    def visual_bounds(self) -> Tuple[int, int, int, int]:
        """Return (left, top, right, bottom) of visible idle sprite in canvas coords."""
        walk = self.window_walk
        if walk:
            x, y = self.canvas_w // 2, self.canvas_h // 2
            a, b = 8 * walk.pixel, math.ceil(4.5 * walk.pixel)
            if walk.angle:
                a, b = b, a
            return x - a, y - b, x + a, y + b
        surf = self._scaled_cache.get("idle") or next(iter(self._scaled_cache.values()), None)
        if surf is None:
            return (0, 0, self.canvas_w, self.canvas_h)
        sw, sh = surf.get_width(), surf.get_height()
        bx = round(self.canvas_w * 0.5 - sw * 0.5)
        by = round(self.ground_y() - 2.0 - sh)
        min_x, min_y, max_x, max_y = self._idle_bbox
        return (
            max(0, bx + min_x),
            max(0, by + min_y),
            min(self.canvas_w, bx + max_x + 1),
            min(self.canvas_h, by + max_y + 1),
        )

    def sprite_hitbox(self, pad: int = 10) -> Tuple[int, int, int, int]:
        """Tight (x, y, w, h) interactive region around sprite so extra jump headroom stays click-through."""
        vl, vt, vr, vb = self.visual_bounds()
        x0 = max(0, vl - pad)
        y0 = max(0, vt - pad)
        x1 = min(self.canvas_w, vr + pad)
        y1 = min(self.canvas_h, vb + pad)
        return (x0, y0, max(24, x1 - x0), max(24, y1 - y0))

    def _get_shadow_surface(self, width: int, height: int) -> cairo.ImageSurface:
        key = (width, height)
        if self._shadow_cache is not None and self._shadow_cache_key == key:
            return self._shadow_cache
        gy = self.ground_y(height)
        max_r_y = max(10, int((height - gy - 3.0) / 0.28))
        shadow_r = max(14, min(56, int(width * 0.23), max_r_y))
        sw = shadow_r * 2 + 4
        sh = max(10, int(shadow_r * 0.54) + 4)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, sw, sh)
        cr = cairo.Context(surf)
        cr.translate(sw * 0.5, sh * 0.5)
        cr.scale(1.0, 0.26)
        pat = cairo.RadialGradient(0, 0, 2, 0, 0, shadow_r)
        pat.add_color_stop_rgba(0.0, 0.04, 0.02, 0.06, 0.38)
        pat.add_color_stop_rgba(1.0, 0.04, 0.02, 0.06, 0.0)
        cr.set_source(pat)
        cr.arc(0, 0, shadow_r, 0, math.tau)
        cr.fill()
        self._shadow_cache = surf
        self._shadow_cache_key = key
        return surf

    def has_sprites(self) -> bool:
        return bool(self.surfaces)

    def set_mood(self, mood: AgentMood, duration: float = 0.0, return_to: AgentMood = AgentMood.IDLE) -> None:
        self.mood = mood
        if mood != AgentMood.SLEEPY:
            self.idle_seconds = 0.0
        if duration > 0.0:
            self._transient_until = self.time + duration
            self._return_mood = return_to
        else:
            self._transient_until = 0.0

        if mood == AgentMood.HAPPY:
            self._spawn_burst("heart", 5)
            self._spawn_burst("sparkle", 6)
        elif mood == AgentMood.ANNOYED:
            if self.spec.particle_style == "cirno":
                self._spawn_burst("icicle", 10)
            elif self.spec.particle_style == "clawd":
                self._spawn_burst("sparkle", 4)
            else:
                self._spawn_burst("ofuda", 6)
                self._spawn_vein()
        elif mood == AgentMood.WORKING:
            if self.spec.particle_style == "cirno":
                self._spawn_burst("icicle", 4)
            elif self.spec.particle_style == "clawd":
                self._spawn_burst("sparkle", 3)
            else:
                self._spawn_burst("ofuda", 4)

    def wake_up(self) -> bool:
        """Wake from sleepy Zzz state cleanly. Returns True if waking from SLEEPY."""
        self.idle_seconds = 0.0
        if self.mood == AgentMood.SLEEPY:
            self.mood = AgentMood.IDLE
            self.scale_x = 0.92
            self.scale_y = 1.12
            return True
        return False

    def set_eye_target(self, dx_px: float, dy_px: float) -> bool:
        """Update pixel eye look direction toward cursor. Returns True if eye offset changed."""
        nx = -1 if dx_px < -90.0 else (1 if dx_px > 90.0 else 0)
        ny = -1 if dy_px < -110.0 else (1 if dy_px > 110.0 else 0)
        if self.facing_left and not self.window_walk:
            nx = -nx
        changed = (nx != self.eye_dx) or (ny != self.eye_dy)
        self.eye_dx, self.eye_dy = nx, ny
        return changed

    def set_waypoint(
        self,
        start_mr: float,
        start_mb: float,
        target_mr: float,
        target_mb: float,
        duration: Optional[float] = None,
        ctrl: Optional[Tuple[float, float]] = None,
    ) -> None:
        """Start a silky quintic-eased quadratic Bezier glide (perimeter-guided when ctrl is set)."""
        dist = math.hypot(target_mr - start_mr, target_mb - start_mb)
        if dist < 12.0:
            self._wp_active = False
            return
        spd = 155.0 if self.spec.id == "clawd" else 105.0
        dur = duration if duration is not None else max(0.85, min(4.8, dist / spd))
        self._wp_active = True
        self._wp_start = (start_mr, start_mb)
        self._wp_target = (target_mr, target_mb)
        if ctrl is not None:
            self._wp_ctrl = ctrl
        else:
            arc = min(85.0, max(16.0, dist * 0.14))
            self._wp_ctrl = ((start_mr + target_mr) * 0.5, (start_mb + target_mb) * 0.5 + arc)
        self._wp_elapsed = 0.0
        self._wp_duration = dur
        self._roam_moving = False
        self.roam_vx = 0.0
        self.roam_vy = 0.0
        # Only flip facing when moving meaningfully horizontally (no nervous flipping on vertical hops!)
        if abs(target_mr - start_mr) > 20.0:
            self.facing_left = (target_mr > start_mr)

    def cancel_waypoint(self) -> None:
        self._wp_active = False

    def is_moving_to_waypoint(self) -> bool:
        return self._wp_active

    def sample_waypoint(self, dt: float) -> Optional[Tuple[float, float, bool]]:
        """Advance smooth quintic-eased quadratic Bezier path. Returns (mr, mb, arrived)."""
        if not self._wp_active:
            return None
        self._wp_elapsed += max(0.0, min(dt, 0.1))
        u = min(1.0, self._wp_elapsed / max(self._wp_duration, 0.05))
        # Quintic smootherstep: zero velocity AND zero acceleration at start & finish (silky smooth!)
        s = u * u * u * (10.0 + u * (-15.0 + 6.0 * u))
        om = 1.0 - s
        mr = om * om * self._wp_start[0] + 2.0 * om * s * self._wp_ctrl[0] + s * s * self._wp_target[0]
        mb = om * om * self._wp_start[1] + 2.0 * om * s * self._wp_ctrl[1] + s * s * self._wp_target[1]
        arrived = u >= 1.0
        if arrived:
            self._wp_active = False
            self._roam_timer = random.uniform(9.0, 18.0)
            self.trigger_landing_squish()
        return mr, mb, arrived

    def visual_state_changed(self) -> bool:
        """Dirty-frame check: returns True only if rendered pixels would actually differ."""
        blink = self.time < self._blink_end
        anim_tick = int(self.time * 15.0) if (self.particles or self.mood in (AgentMood.WORKING, AgentMood.APPROVAL)) else 0
        if self.window_walk:
            walk = self.window_walk
            key = (self.mood, walk.stage, walk.angle, walk.pixel, blink, walk.moving, self.eye_dx, self.eye_dy,
                   int(self.time * 2 if walk.stage == "seat" else walk.phase), round(self._cur_opacity, 2))
            if key == self._last_visual_key:
                return False
            self._last_visual_key = key
            return True
        key = (
            self.mood.value,
            round(self.offset_y),
            round(self.tilt_deg * 2.0),
            round(self.scale_x, 2),
            round(self.scale_y, 2),
            self.facing_left,
            self.eye_dx,
            self.eye_dy,
            blink,
            round(self._cur_opacity, 2),
            len(self.particles),
            anim_tick,
        )
        if key == self._last_visual_key:
            return False
        self._last_visual_key = key
        return True

    def is_spring_active(self) -> bool:
        """True while elastic jelly squash-stretch or rotational spring is still settling."""
        return (
            abs(self.scale_x - 1.0) >= 0.004
            or abs(self.scale_y - 1.0) >= 0.004
            or abs(self._sx_vel) >= 0.06
            or abs(self._sy_vel) >= 0.06
            or abs(self._tilt_vel) >= 2.0
        )

    def trigger_landing_squish(self, strength: float = 1.0) -> None:
        s = max(0.3, min(1.35, float(strength)))
        self.scale_x = min(1.24, 1.0 + 0.18 * s)
        self.scale_y = max(0.76, 1.0 - 0.16 * s)
        self._sx_vel = 0.65 * s
        self._sy_vel = -0.65 * s
        self._spawn_burst("sparkle", max(2, min(7, int(round(3.5 * s)))))

    def trigger_wall_bonk(self, hit_right: bool, strength: float = 1.0) -> None:
        """Horizontal wall-splat elastic squish + recoil spin when rebounding off a screen edge."""
        s = max(0.35, min(1.35, float(strength)))
        self.scale_x = max(0.78, 1.0 - 0.17 * s)
        self.scale_y = min(1.22, 1.0 + 0.15 * s)
        self._sx_vel = -0.75 * s
        self._sy_vel = 0.75 * s
        self._tilt_vel += (-195.0 if hit_right else 195.0) * s
        self.facing_left = hit_right
        self._spawn_burst("sparkle", max(2, min(6, int(round(3.0 * s)))))

    def trigger_ceiling_bonk(self, strength: float = 1.0) -> None:
        """Top-edge bonk squash when hitting the top of the monitor."""
        s = max(0.35, min(1.25, float(strength)))
        self.scale_x = min(1.22, 1.0 + 0.16 * s)
        self.scale_y = max(0.78, 1.0 - 0.15 * s)
        self._sx_vel = 0.55 * s
        self._sy_vel = -0.55 * s
        self._spawn_burst("sparkle", 3)

    def trigger_hop_stretch(self, strength: float = 1.0) -> None:
        """Elastic upward stretch when launching into a throw or playful hop."""
        s = max(0.35, min(1.2, float(strength)))
        self.scale_x = max(0.84, 1.0 - 0.12 * s)
        self.scale_y = min(1.20, 1.0 + 0.14 * s)
        self._sx_vel = -0.35 * s
        self._sy_vel = 0.55 * s

    def trigger_poke(self) -> Tuple[AgentMood, str]:
        now = self.time
        self._poke_times = [t for t in self._poke_times if now - t < 4.5]
        self._poke_times.append(now)
        self.scale_x = 1.14
        self.scale_y = 0.88
        if len(self._poke_times) >= 4:
            self._poke_times.clear()
            self.set_mood(AgentMood.ANNOYED, duration=3.2)
            return AgentMood.ANNOYED, random.choice(self.spec.annoyed_lines)
        self.set_mood(AgentMood.HAPPY if len(self._poke_times) == 1 else AgentMood.THINKING, duration=1.8)
        return self.mood, self.spec.poke_lines[(len(self._poke_times) - 1) % len(self.spec.poke_lines)]

    def on_pointer_hover(self, x: float, y: float) -> Optional[str]:
        """Detect gentle back-and-forth headpatting over the upper portion of the character."""
        _vl, vis_t, _vr, vis_b = self.visual_bounds()
        head_cutoff = max(self.canvas_h * 0.50, vis_t + (vis_b - vis_t) * 0.62)
        if self.dragging or y > head_cutoff:
            self._pat_last_x = None
            self._pat_accum = max(0.0, self._pat_accum - 0.15)
            return None
        if self._pat_last_x is not None:
            dx = x - self._pat_last_x
            if abs(dx) > 4.0:
                cur_dir = 1 if dx > 0 else -1
                if self._pat_last_dir != 0 and cur_dir != self._pat_last_dir:
                    self._pat_accum += 1.0
                self._pat_last_dir = cur_dir
                self._pat_last_x = x
        else:
            self._pat_last_x = x

        if self._pat_accum >= 3.0 and self.time >= self._pat_cooldown_until:
            self._pat_accum = 0.0
            self._pat_cooldown_until = self.time + 4.5
            self.scale_x = 1.10
            self.scale_y = 0.92
            self.set_mood(AgentMood.HAPPY, duration=2.6)
            self._spawn_burst("heart", 6)
            return random.choice(self.spec.headpat_lines)
        return None

    def trigger_danmaku_at(self, towards_left: bool) -> None:
        """Playful visual danmaku shot during Reimu <-> Cirno banter."""
        self.facing_left = towards_left
        dir_x = -1.0 if towards_left else 1.0
        kind = "icicle" if self.spec.particle_style == "cirno" else "ofuda"
        for i in range(5):
            ang = math.radians(-24 + i * 12)
            spd = random.uniform(75.0, 115.0)
            self.particles.append(Particle(
                kind=kind,
                x=self.canvas_w * 0.5 + dir_x * 24.0,
                y=self.canvas_h * 0.52,
                vx=dir_x * math.cos(ang) * spd,
                vy=math.sin(ang) * spd - 10.0,
                life=0.0,
                max_life=1.1,
                size=random.uniform(9.0, 13.0),
                rot=ang if dir_x > 0 else math.pi - ang,
                vrot=random.uniform(-3.0, 3.0),
                color=self.spec.accent_rgb,
            ))

    def _spawn_vein(self) -> None:
        self.particles.append(Particle(
            kind="vein",
            x=self.canvas_w * 0.64,
            y=self.canvas_h * 0.25,
            vx=0.0,
            vy=-4.0,
            life=0.0,
            max_life=1.6,
            size=12.0,
            color=(0.95, 0.20, 0.26),
        ))

    def _spawn_burst(self, kind: str, count: int) -> None:
        cx, cy = self.canvas_w * 0.5, self.canvas_h * 0.42
        for _ in range(count):
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(28.0, 72.0)
            self.particles.append(Particle(
                kind=kind,
                x=cx + random.uniform(-24.0, 24.0),
                y=cy + random.uniform(-24.0, 14.0),
                vx=math.cos(ang) * spd * (0.45 if kind == "heart" else 1.0),
                vy=-abs(math.sin(ang) * spd) - (22.0 if kind == "heart" else 0.0),
                life=0.0,
                max_life=random.uniform(0.8, 1.5),
                size=random.uniform(7.0, 12.0),
                rot=random.uniform(0.0, math.tau),
                vrot=random.uniform(-3.5, 3.5),
                color=(1.0, 0.42, 0.58) if kind == "heart" else self.spec.accent_rgb,
            ))

    def step(self, dt: float) -> Tuple[float, float, bool]:
        """Advance animation, roaming velocity, and particles.

        Returns ``(roam_dx, roam_dy, needs_redraw)``.
        """
        dt = max(0.0, min(dt, 0.5))
        self.time += dt
        if self._transient_until > 0.0 and self.time >= self._transient_until:
            self.mood = self._return_mood
            self._transient_until = 0.0

        # 2nd-order damped harmonic elastic jelly spring for (scale_x, scale_y)
        if self.is_spring_active():
            spring_dt = min(dt, 0.05)
            substeps = 2 if spring_dt > 0.022 else 1
            sdt = spring_dt / substeps
            k_spring = 250.0
            c_damp = 16.5
            for _ in range(substeps):
                self._sx_vel += ((1.0 - self.scale_x) * k_spring - self._sx_vel * c_damp) * sdt
                self._sy_vel += ((1.0 - self.scale_y) * k_spring - self._sy_vel * c_damp) * sdt
                self.scale_x = max(0.76, min(1.24, self.scale_x + self._sx_vel * sdt))
                self.scale_y = max(0.76, min(1.24, self.scale_y + self._sy_vel * sdt))
            if (
                abs(self.scale_x - 1.0) < 0.004
                and abs(self.scale_y - 1.0) < 0.004
                and abs(self._sx_vel) < 0.06
                and abs(self._sy_vel) < 0.06
            ):
                self.scale_x = 1.0
                self.scale_y = 1.0
                self._sx_vel = 0.0
                self._sy_vel = 0.0

        # Smooth translucency interpolation
        if self.dragging or self.hovered:
            target_alpha = min(1.0, max(self.base_opacity, 0.98))
        elif self.ghost_fade:
            target_alpha = min(self.base_opacity, 0.56)
        elif self.mood == AgentMood.SLEEPY:
            target_alpha = min(self.base_opacity, 0.72)
        else:
            target_alpha = self.base_opacity
        self._cur_opacity += (target_alpha - self._cur_opacity) * min(1.0, dt * 8.0)

        t = self.time
        m = self.mood
        roam_dx = 0.0
        roam_dy = 0.0

        # Auto-doze into cozy SLEEPY (Zzz) state after extended calm inactivity (saves even more CPU!)
        if m == AgentMood.IDLE and not self.paused_for_menu and not self.dragging and not self.falling and ((not self._wp_active and not self._roam_moving) or self.doze_after_seconds == math.inf):
            self.idle_seconds += dt
            if self.idle_seconds >= self.doze_after_seconds:
                self.mood = AgentMood.SLEEPY
                m = AgentMood.SLEEPY
        elif m != AgentMood.SLEEPY:
            self.idle_seconds = 0.0

        # Natural blink scheduler for open-eye states
        if m in (AgentMood.IDLE, AgentMood.THINKING) and t >= self._next_blink:
            self._blink_end = t + 0.14
            self._next_blink = t + random.uniform(3.0, 6.2)

        # Autonomous local organic strolls (paused when pinned, menu open, following waypoint, or dozing!)
        if self.window_walk or self._wp_active or self.pinned or self.paused_for_menu or m == AgentMood.SLEEPY:
            self._roam_moving = False
            self.roam_vx = 0.0
            self.roam_vy = 0.0
        elif self.roam_enabled and m == AgentMood.IDLE and not self.dragging and not self.falling:
            self._roam_timer -= dt
            if self._roam_timer <= 0.0:
                if self._roam_moving:
                    self._roam_moving = False
                    self.roam_vx = 0.0
                    self.roam_vy = 0.0
                    self._roam_timer = random.uniform(8.0, 18.0)
                else:
                    self._roam_moving = True
                    if self.spec.id == "clawd":
                        speed_x = random.uniform(55.0, 88.0)
                        duration = random.uniform(2.2, 4.8)
                    elif self.spec.id == "cirno":
                        speed_x = random.uniform(55.0, 85.0)
                        duration = random.uniform(2.8, 5.5)
                    else:
                        speed_x = random.uniform(42.0, 68.0)
                        duration = random.uniform(2.4, 5.0)
                    direction = random.choice((-1.0, 1.0))
                    self.roam_vx = direction * speed_x
                    self.facing_left = direction < 0
                    if self.roam_area == "screen" and not self.gravity_mode:
                        self.roam_vy = random.choice((-1.0, 0.0, 0.0, 1.0)) * random.uniform(22.0, 44.0)
                    else:
                        self.roam_vy = 0.0
                    self._roam_timer = duration
            if self._roam_moving:
                roam_dx = self.roam_vx * dt
                roam_dy = self.roam_vy * dt
        else:
            self._roam_moving = False
            self.roam_vx = 0.0
            self.roam_vy = 0.0

        # Compute animated vertical bounce & pendulum/trajectory tilt (proportional to canvas scale -> zero clipping!)
        hs = self._hop_scale()
        if self.dragging:
            # Real damped pendulum spring driven by mouse swing velocity!
            target_tilt = max(-22.0, min(22.0, self.drag_vx * 0.28 + 4.5 * math.sin(t * 7.5)))
            rdt = min(dt, 0.05)
            self._tilt_vel += ((target_tilt - self.tilt_deg) * 145.0 - self._tilt_vel * 10.5) * rdt
            self.tilt_deg = max(-22.0, min(22.0, self.tilt_deg + self._tilt_vel * rdt))
            self.offset_y = 0.0
        elif self.falling:
            # Airborne / bouncing / sliding rigid-body tilt coupled smoothly to horizontal velocity!
            target_tilt = max(-22.0, min(22.0, self.physics_vx * 0.022))
            rdt = min(dt, 0.05)
            self._tilt_vel += ((target_tilt - self.tilt_deg) * 120.0 - self._tilt_vel * 9.5) * rdt
            self.tilt_deg = max(-22.0, min(22.0, self.tilt_deg + self._tilt_vel * rdt))
            self.offset_y = 0.0
        elif m == AgentMood.WORKING:
            self._tilt_vel = 0.0
            self.offset_y = (-10.0 - 6.0 * math.sin(t * 5.2)) * hs
            self.tilt_deg = 4.5 * math.sin(t * 5.2)
        elif m == AgentMood.APPROVAL:
            self._tilt_vel = 0.0
            self.offset_y = -10.0 * abs(math.sin(t * 5.0)) * hs
            self.tilt_deg = 5.0 * math.sin(t * 7.0)
        elif m == AgentMood.HAPPY:
            self._tilt_vel = 0.0
            hop = abs(math.sin(t * 7.0))
            self.offset_y = -16.0 * hop * hs
            self.tilt_deg = 6.5 * math.sin(t * 5.5)
        elif m == AgentMood.ANNOYED:
            self._tilt_vel = 0.0
            self.offset_y = -4.0 * abs(math.sin(t * 14.0)) * hs
            self.tilt_deg = 7.5 * math.sin(t * 26.0)
        elif m == AgentMood.TALKING:
            self._tilt_vel = 0.0
            self.offset_y = -5.5 * abs(math.sin(t * 6.0)) * hs
            self.tilt_deg = 3.0 * math.sin(t * 4.5)
        elif m == AgentMood.THINKING:
            self._tilt_vel = 0.0
            self.offset_y = (-4.0 - 2.5 * math.sin(t * 2.2)) * hs
            self.tilt_deg = 0.0 if self.style == "pixel" else (-5.5 + 1.5 * math.sin(t * 1.8))
        elif m == AgentMood.SLEEPY:
            self._tilt_vel = 0.0
            # Slow cozy dozing breath
            self.offset_y = -1.2 * math.sin(t * 1.1) * hs
            self.tilt_deg = 0.0
        elif self._roam_moving or self._wp_active:
            self._tilt_vel = 0.0
            hop_freq = 7.5 if self.spec.id == "cirno" else (5.6 if self.spec.id == "clawd" else 4.2)
            hop_amp = (11.0 if self.spec.id == "cirno" else (7.0 if self.spec.id == "clawd" else 6.0)) * hs
            self.offset_y = -hop_amp * abs(math.sin(t * hop_freq))
            self.tilt_deg = (3.0 if self.spec.id == "clawd" else 5.0) * math.sin(t * hop_freq)
        else:
            # Gentle living breathing / floating idle (relax any residual spin smoothly to 0!)
            self.offset_y = (-4.0 * math.sin(t * 2.4) if self.spec.id == "cirno" else -2.2 * math.sin(t * 2.0)) * hs
            base_tilt = 0.0 if self.style == "pixel" else 1.5 * math.sin(t * 1.4)
            if abs(self.tilt_deg - base_tilt) > 0.4 or abs(self._tilt_vel) >= 2.0:
                rdt = min(dt, 0.05)
                self._tilt_vel += ((base_tilt - self.tilt_deg) * 140.0 - self._tilt_vel * 14.0) * rdt
                self.tilt_deg = max(-22.0, min(22.0, self.tilt_deg + self._tilt_vel * rdt))
                if abs(self.tilt_deg - base_tilt) < 0.35 and abs(self._tilt_vel) < 2.0:
                    self.tilt_deg = base_tilt
                    self._tilt_vel = 0.0
            else:
                self.tilt_deg = base_tilt
                self._tilt_vel = 0.0

        # Ambient particles (gentle rate when idle; sleepy floating Zzz when dozing!)
        self._particle_accum += dt
        if m == AgentMood.SLEEPY:
            if self._particle_accum >= 1.6:
                self._particle_accum = 0.0
                self.particles.append(Particle(
                    kind="zzz",
                    x=self.canvas_w * 0.66,
                    y=self.canvas_h * 0.36,
                    vx=8.0,
                    vy=-16.0,
                    life=0.0,
                    max_life=2.0,
                    size=random.uniform(9.0, 13.0),
                    color=(0.86, 0.84, 0.96),
                ))
        else:
            rate = 0.28 if m in (AgentMood.WORKING, AgentMood.APPROVAL) else (1.8 if self.spec.particle_style == "cirno" else 2.5)
            if self._particle_accum >= rate:
                self._particle_accum = 0.0
                if self.spec.particle_style == "cirno":
                    self.particles.append(Particle(
                        kind="nine" if m == AgentMood.WORKING and random.random() < 0.35 else "snow",
                        x=random.uniform(self.canvas_w * 0.18, self.canvas_w * 0.82),
                        y=random.uniform(self.canvas_h * 0.14, self.canvas_h * 0.38),
                        vx=random.uniform(-12.0, 12.0),
                        vy=random.uniform(14.0, 28.0),
                        life=0.0,
                        max_life=random.uniform(1.4, 2.4),
                        size=random.uniform(5.0, 9.0),
                        rot=random.uniform(0.0, math.tau),
                        vrot=random.uniform(-1.5, 1.5),
                        color=(0.75, 0.94, 1.0),
                    ))
                elif m == AgentMood.WORKING and self.spec.particle_style == "hakurei":
                    self.particles.append(Particle(
                        kind="ofuda",
                        x=random.uniform(self.canvas_w * 0.16, self.canvas_w * 0.84),
                        y=random.uniform(self.canvas_h * 0.28, self.canvas_h * 0.72),
                        vx=random.uniform(-18.0, 18.0),
                        vy=random.uniform(-24.0, -10.0),
                        life=0.0,
                        max_life=1.2,
                        size=10.0,
                        rot=random.uniform(-0.35, 0.35),
                        vrot=random.uniform(-1.2, 1.2),
                        color=self.spec.accent_rgb,
                    ))
                elif m == AgentMood.WORKING and self.spec.particle_style == "clawd":
                    self.particles.append(Particle(
                        kind="sparkle",
                        x=random.uniform(self.canvas_w * 0.24, self.canvas_w * 0.76),
                        y=random.uniform(self.canvas_h * 0.16, self.canvas_h * 0.40),
                        vx=random.uniform(-8.0, 8.0),
                        vy=random.uniform(-18.0, -8.0),
                        life=0.0,
                        max_life=0.95,
                        size=random.uniform(6.0, 9.0),
                        color=(0.98, 0.82, 0.42),
                    ))

        # Step particles
        alive: List[Particle] = []
        for p in self.particles:
            p.life += dt
            if p.life < p.max_life:
                p.x += p.vx * dt
                p.y += p.vy * dt
                p.rot += p.vrot * dt
                alive.append(p)
        self.particles = alive[-36:]  # hard cap keeps rendering ultra-fast

        return roam_dx, roam_dy, True

    # ------------------------------------------------------------------
    # Crisp 2D Cairo Drawing
    # ------------------------------------------------------------------

    def draw(self, cr: cairo.Context, width: int, height: int) -> None:
        # Clear to pure transparent RGBA
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()

        if self.window_walk:
            self.window_walk.draw(cr, self, width, height)
            return
        cx = width * 0.5
        ground_y = self.ground_y(height)
        t = self.time
        m = self.mood
        alpha_mul = max(0.25, min(1.0, self._cur_opacity))

        # 1. Soft translucent ground shadow (cached surface — zero per-frame gradient rasterization!)
        shadow_surf = self._get_shadow_surface(width, height)
        shadow_scale = max(0.45, 1.0 + self.offset_y / 48.0)
        cr.save()
        cr.translate(cx, ground_y)
        if abs(shadow_scale - 1.0) > 0.03:
            cr.scale(shadow_scale, shadow_scale)
        cr.set_source_surface(shadow_surf, -shadow_surf.get_width() * 0.5, -shadow_surf.get_height() * 0.5)
        cr.get_source().set_filter(cairo.FILTER_FAST)
        cr.paint_with_alpha(alpha_mul)
        cr.restore()

        # 2. Back aura: clean minimal pulse ring for Clawd, magic circle for Touhou characters
        if m in (AgentMood.WORKING, AgentMood.APPROVAL):
            r, g, b = (0.98, 0.74, 0.18) if m == AgentMood.APPROVAL else self.spec.accent_rgb
            pulse = 0.55 + 0.25 * math.sin(t * 6.0)
            aura_r = min(width, height) * 0.30
            cr.save()
            cr.translate(cx, ground_y - height * 0.32 + self.offset_y * 0.5)
            if self.spec.particle_style == "clawd":
                cr.set_source_rgba(r, g, b, 0.28 * pulse)
                cr.set_line_width(2.0)
                cr.arc(0, 0, aura_r * (0.95 + 0.08 * math.sin(t * 5.0)), 0, math.tau)
                cr.stroke()
            else:
                cr.rotate(t * 1.4)
                cr.set_source_rgba(r, g, b, 0.32 * pulse)
                cr.set_line_width(2.0)
                cr.arc(0, 0, aura_r, 0, math.tau)
                cr.stroke()
                cr.set_source_rgba(r, g, b, 0.22 * pulse)
                cr.set_line_width(1.3)
                for k in range(6):
                    a1 = k * math.tau / 6.0
                    a2 = (k + 2) * math.tau / 6.0
                    cr.move_to(math.cos(a1) * aura_r * 0.94, math.sin(a1) * aura_r * 0.94)
                    cr.line_to(math.cos(a2) * aura_r * 0.94, math.sin(a2) * aura_r * 0.94)
                cr.stroke()
            cr.restore()

        # 3. Orbiting Yin-Yang orbs (Reimu 2D only — keep pixel/yinyang ultra clean!)
        show_orbs = self.spec.id == "reimu" and self.style == "2d"
        orb_angle = t * (3.6 if m == AgentMood.WORKING else 1.25)
        orb_rx = width * 0.35
        orb_r = max(6.0, width * 0.048)
        if show_orbs:
            for phase in (0.0, math.pi):
                ang = orb_angle + phase
                if math.sin(ang) < 0:
                    self._draw_yinyang_orb(cr, cx + math.cos(ang) * orb_rx, height * 0.50 + math.sin(ang) * 16.0 + self.offset_y * 0.4, orb_r, ang * 2.0)

        # 4. Main 2D Chibi or Pixel Buddy Sprite using pre-scaled cache (10x+ faster than per-frame FILTER_BEST!)
        pose_name = MOOD_TO_POSE.get(m, "idle")
        draw_dynamic_clawd_eyes = False
        if self.spec.id == "clawd" and self.style == "pixel":
            if m in (AgentMood.IDLE, AgentMood.THINKING) and t < self._blink_end and "blink" in self._scaled_cache:
                pose_name = "blink"
            elif m in (AgentMood.IDLE, AgentMood.THINKING, AgentMood.TALKING) and "eyeless" in self._scaled_cache:
                pose_name = "eyeless"
                draw_dynamic_clawd_eyes = True
            elif m in (AgentMood.WORKING, AgentMood.APPROVAL) and "working_eyeless" in self._scaled_cache:
                pose_name = "working_eyeless"
                draw_dynamic_clawd_eyes = True
            elif m == AgentMood.SLEEPY and "sleepy" in self._scaled_cache:
                pose_name = "sleepy"

        surf = self._scaled_cache.get(pose_name) or self._scaled_cache.get("idle") or next(iter(self._scaled_cache.values()), None)
        if surf is not None:
            sw, sh = surf.get_width(), surf.get_height()
            # Keep pixel-art vertical scale crisp in calm idle (no sub-pixel snap jitter!)
            if self.style == "pixel" and m in (AgentMood.IDLE, AgentMood.SLEEPY, AgentMood.THINKING) and not self.dragging:
                breathe = 1.0
            else:
                breathe = 1.0 + (0.012 if m == AgentMood.SLEEPY else 0.015) * math.sin(t * (1.2 if m == AgentMood.SLEEPY else 2.4))
            sx = self.scale_x * (-1.0 if self.facing_left else 1.0)
            sy = self.scale_y * breathe

            def _paint_clawd_eyes(ox: float, oy: float) -> None:
                if not draw_dynamic_clawd_eyes:
                    return
                # Clawd grid is 18x14; eyes sit at cols 5 & 12, rows 5..6, shifted by +-1 pixel toward cursor!
                px_w = sw / 18.0
                px_h = sh / 14.0
                ex_shift = max(-1, min(1, self.eye_dx))
                ey_shift = max(-1, min(1, self.eye_dy))
                cr.set_source_rgba(0.122, 0.102, 0.090, alpha_mul)  # #1F1A17 dark espresso
                for col in (5, 12):
                    ex = ox + (col + ex_shift * 0.75) * px_w
                    ey = oy + (5.0 + ey_shift * 0.55) * px_h
                    cr.rectangle(round(ex), round(ey), max(2, round(px_w)), max(3, round(px_h * 2.0)))
                cr.fill()

            cr.save()
            # Fast integer-aligned blit when upright & unscaled (hits pixman SIMD memcpy path!)
            if (
                not self.facing_left
                and abs(self.tilt_deg) < 1.2
                and abs(sx - 1.0) < 0.02
                and abs(sy - 1.0) < 0.02
            ):
                bx = round(cx - sw * 0.5)
                by = round(ground_y - 2.0 + self.offset_y - sh)
                cr.set_source_surface(surf, bx, by)
                cr.get_source().set_filter(cairo.FILTER_NEAREST)
                if alpha_mul >= 0.99:
                    cr.paint()
                else:
                    cr.paint_with_alpha(alpha_mul)
                _paint_clawd_eyes(bx, by)
            else:
                cr.translate(cx, ground_y - 2.0 + self.offset_y)
                if abs(self.tilt_deg) >= 0.5:
                    # Pivot around lower torso / center of mass so +-22deg swings stay centered in canvas!
                    pivot_y = -sh * 0.40 * sy
                    cr.translate(0.0, pivot_y)
                    cr.rotate(math.radians(self.tilt_deg))
                    cr.translate(0.0, -pivot_y)
                cr.scale(sx, sy)
                cr.set_source_surface(surf, -sw * 0.5, -sh)
                cr.get_source().set_filter(cairo.FILTER_NEAREST if self.style == "pixel" else cairo.FILTER_FAST)
                if alpha_mul >= 0.99:
                    cr.paint()
                else:
                    cr.paint_with_alpha(alpha_mul)
                _paint_clawd_eyes(-sw * 0.5, -sh)
            cr.restore()

        # 5. Orbiting Yin-Yang orbs (Reimu 2D) — front half in front of sprite
        if show_orbs:
            for phase in (0.0, math.pi):
                ang = orb_angle + phase
                if math.sin(ang) >= 0:
                    self._draw_yinyang_orb(cr, cx + math.cos(ang) * orb_rx, height * 0.50 + math.sin(ang) * 16.0 + self.offset_y * 0.4, orb_r * 1.08, ang * 2.0)

        # 6. Foreground particles (soft edge fade so drifting Zzz/sparkles never clip harshly at canvas edge)
        for p in self.particles:
            edge_dist = min(p.x, p.y, width - p.x, height - p.y)
            if edge_dist <= 1.0:
                continue
            edge_fade = min(1.0, edge_dist / 12.0)
            alpha = max(0.0, 1.0 - (p.life / p.max_life) ** 1.6) * edge_fade
            if alpha > 0.02:
                self._draw_particle(cr, p, alpha)

    def _draw_yinyang_orb(self, cr: cairo.Context, x: float, y: float, r: float, spin: float) -> None:
        cr.save()
        cr.translate(x, y)
        # Soft glow
        pat = cairo.RadialGradient(0, 0, r * 0.3, 0, 0, r * 1.9)
        pat.add_color_stop_rgba(0.0, 0.96, 0.25, 0.34, 0.32)
        pat.add_color_stop_rgba(1.0, 0.96, 0.25, 0.34, 0.0)
        cr.set_source(pat)
        cr.arc(0, 0, r * 1.9, 0, math.tau)
        cr.fill()

        cr.rotate(spin)
        # White base circle + red outline
        cr.set_source_rgb(0.99, 0.97, 0.96)
        cr.arc(0, 0, r, 0, math.tau)
        cr.fill()
        # Red half
        cr.set_source_rgb(0.86, 0.14, 0.20)
        cr.arc(0, 0, r, -math.pi * 0.5, math.pi * 0.5)
        cr.fill()
        # S-curve circles
        cr.arc(0, -r * 0.5, r * 0.5, 0, math.tau)
        cr.fill()
        cr.set_source_rgb(0.99, 0.97, 0.96)
        cr.arc(0, r * 0.5, r * 0.5, 0, math.tau)
        cr.fill()
        # Dots
        cr.arc(0, -r * 0.5, r * 0.17, 0, math.tau)
        cr.fill()
        cr.set_source_rgb(0.86, 0.14, 0.20)
        cr.arc(0, r * 0.5, r * 0.17, 0, math.tau)
        cr.fill()
        # Crisp outer rim
        cr.set_source_rgb(0.55, 0.08, 0.13)
        cr.set_line_width(1.3)
        cr.arc(0, 0, r, 0, math.tau)
        cr.stroke()
        cr.restore()

    def _draw_particle(self, cr: cairo.Context, p: Particle, alpha: float) -> None:
        r, g, b = p.color
        cr.save()
        cr.translate(p.x, p.y)
        cr.rotate(p.rot)

        if p.kind == "heart":
            s = p.size * 0.55
            cr.set_source_rgba(1.0, 0.36, 0.54, alpha)
            cr.move_to(0, s * 0.7)
            cr.curve_to(-s * 1.4, -s * 0.3, -s * 0.8, -s * 1.3, 0, -s * 0.45)
            cr.curve_to(s * 0.8, -s * 1.3, s * 1.4, -s * 0.3, 0, s * 0.7)
            cr.fill()

        elif p.kind == "sparkle":
            s = p.size * 0.7
            cr.set_source_rgba(1.0, 0.93, 0.55, alpha)
            cr.move_to(0, -s)
            cr.line_to(s * 0.28, -s * 0.28)
            cr.line_to(s, 0)
            cr.line_to(s * 0.28, s * 0.28)
            cr.line_to(0, s)
            cr.line_to(-s * 0.28, s * 0.28)
            cr.line_to(-s, 0)
            cr.line_to(-s * 0.28, -s * 0.28)
            cr.close_path()
            cr.fill()

        elif p.kind == "snow":
            s = p.size * 0.65
            cr.set_source_rgba(0.80, 0.96, 1.0, alpha * 0.9)
            cr.set_line_width(1.5)
            for k in range(3):
                ang = k * math.pi / 3.0
                dx, dy = math.cos(ang) * s, math.sin(ang) * s
                cr.move_to(-dx, -dy)
                cr.line_to(dx, dy)
            cr.stroke()

        elif p.kind == "icicle":
            s = p.size
            cr.set_source_rgba(0.45, 0.88, 1.0, alpha)
            cr.move_to(s, 0)
            cr.line_to(0, -s * 0.38)
            cr.line_to(-s * 0.7, 0)
            cr.line_to(0, s * 0.38)
            cr.close_path()
            cr.fill_preserve()
            cr.set_source_rgba(0.95, 0.99, 1.0, alpha)
            cr.set_line_width(1.2)
            cr.stroke()

        elif p.kind == "ofuda":
            w, h = p.size * 0.72, p.size * 1.35
            cr.set_source_rgba(0.99, 0.96, 0.90, alpha)
            cr.rectangle(-w * 0.5, -h * 0.5, w, h)
            cr.fill_preserve()
            cr.set_source_rgba(0.84, 0.14, 0.20, alpha)
            cr.set_line_width(1.4)
            cr.stroke()
            cr.move_to(0, -h * 0.32)
            cr.line_to(0, h * 0.32)
            cr.stroke()

        elif p.kind == "nine":
            cr.set_source_rgba(0.32, 0.84, 1.0, alpha)
            cr.set_line_width(1.8)
            cr.arc(0, 0, p.size * 0.95, 0, math.tau)
            cr.stroke()
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(p.size * 1.3)
            cr.move_to(-p.size * 0.42, p.size * 0.46)
            cr.show_text("9")

        elif p.kind == "zzz":
            cr.set_source_rgba(r, g, b, alpha * 0.9)
            cr.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(p.size)
            cr.move_to(-p.size * 0.35, p.size * 0.35)
            cr.show_text("z" if p.size < 11.0 else "Z")

        elif p.kind == "vein":
            s = p.size * 0.55
            cr.set_source_rgba(r, g, b, alpha)
            cr.set_line_width(2.4)
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                cr.move_to(sx * s, sy * s * 0.28)
                cr.line_to(sx * s * 0.28, sy * s * 0.28)
                cr.line_to(sx * s * 0.28, sy * s)
            cr.stroke()

        cr.restore()
