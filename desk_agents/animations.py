"""Procedural animation & expression state machine for 3D Hakurei Reimu.

Drives hierarchical glTF node transforms (head look-at cursor, breathing, ribbon &
sleeve secondary motion, gohei wave, orbiting Yin-Yang orbs, casting ofuda) and
selects the active cell in Reimu's 4x2 facial expression atlas.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Tuple

EXPRESSION_CELLS: Dict[str, Tuple[int, int]] = {
    "neutral": (0, 0),
    "blink": (1, 0),
    "happy": (2, 0),
    "thinking": (3, 0),
    "working": (0, 1),
    "approval": (1, 1),
    "annoyed": (2, 1),
    "talking": (3, 1),
}

# Accent aura color (RGB) applied to orbiting Yin-Yang orbs & emissive tint per state
STATE_ORBS_TINT: Dict[str, Tuple[float, float, float]] = {
    "idle": (0.14, 0.05, 0.06),
    "thinking": (0.12, 0.14, 0.34),
    "working": (0.42, 0.08, 0.12),
    "approval": (0.50, 0.36, 0.04),
    "talking": (0.28, 0.10, 0.14),
    "happy": (0.42, 0.18, 0.24),
    "annoyed": (0.55, 0.05, 0.05),
    "dragging": (0.30, 0.20, 0.08),
    "sleepy": (0.08, 0.08, 0.16),
}


class AgentMood(str, Enum):
    IDLE = "idle"
    THINKING = "thinking"
    WORKING = "working"
    APPROVAL = "approval"
    TALKING = "talking"
    HAPPY = "happy"
    ANNOYED = "annoyed"
    DRAGGING = "dragging"
    SLEEPY = "sleepy"


@dataclass
class PoseFrame:
    # node_name -> ((dx, dy, dz), (rx_deg, ry_deg, rz_deg), (sx, sy, sz))
    overrides: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]]
    expression: str
    atlas_col: int
    atlas_row: int
    orb_emissive: Tuple[float, float, float]
    show_ofuda: bool


class ReimuAnimator:
    """Real-time procedural animator for Reimu's articulated glTF rig."""

    def __init__(self) -> None:
        self.mood: AgentMood = AgentMood.IDLE
        self.time: float = 0.0
        self._mood_timer: float = 0.0
        self._transient_until: float = 0.0
        self._return_mood: AgentMood = AgentMood.IDLE

        # Smooth look-at cursor target in normalized [-1, 1] space
        self.target_look_x: float = 0.0
        self.target_look_y: float = 0.0
        self._look_x: float = 0.0
        self._look_y: float = 0.0

        # Smooth user yaw drag spin (for rotating 3D model subtly)
        self.user_yaw_deg: float = 0.0
        self._target_yaw_deg: float = 0.0

        # Blink scheduler
        self._next_blink: float = 2.8
        self._blink_end: float = 0.0

        # Poke / click counter for comic annoyed reaction
        self._poke_times: list[float] = []

        # Orb orbital angle (accumulates smoothly so speed changes never jump!)
        self._orb_angle: float = 0.0
        self._ofuda_angle: float = 0.0

    def set_mood(self, mood: AgentMood, duration: float = 0.0, return_to: AgentMood = AgentMood.IDLE) -> None:
        self.mood = mood
        self._mood_timer = 0.0
        if duration > 0.0:
            self._transient_until = self.time + duration
            self._return_mood = return_to
        else:
            self._transient_until = 0.0

    def trigger_poke(self) -> Tuple[AgentMood, str]:
        """Register a user click/poke on Reimu. Rapid pokes trigger her annoyed reaction."""
        now = self.time
        self._poke_times = [t for t in self._poke_times if now - t < 4.0]
        self._poke_times.append(now)
        if len(self._poke_times) >= 4:
            self._poke_times.clear()
            self.set_mood(AgentMood.ANNOYED, duration=3.0, return_to=AgentMood.IDLE)
            return AgentMood.ANNOYED, "Này, chọc nhiều thế! Không cúng dường mà cứ phá là sao hả?!"
        if len(self._poke_times) == 1:
            self.set_mood(AgentMood.HAPPY, duration=1.6, return_to=AgentMood.IDLE)
            return AgentMood.HAPPY, "Hửm? Có chuyện gì cần ta dọn dẹp không?"
        self.set_mood(AgentMood.THINKING, duration=1.5, return_to=AgentMood.IDLE)
        return AgentMood.THINKING, "Có việc thì nói thẳng đi, đừng chọc nữa."

    def set_look_target(self, nx: float, ny: float) -> None:
        self.target_look_x = max(-1.0, min(1.0, nx))
        self.target_look_y = max(-1.0, min(1.0, ny))

    def step(self, dt: float) -> PoseFrame:
        dt = max(0.0, min(dt, 0.1))
        self.time += dt
        self._mood_timer += dt

        if self._transient_until > 0.0 and self.time >= self._transient_until:
            self.mood = self._return_mood
            self._transient_until = 0.0
            self._mood_timer = 0.0

        # Smooth cursor tracking
        lerp = min(1.0, dt * 7.5)
        self._look_x += (self.target_look_x - self._look_x) * lerp
        self._look_y += (self.target_look_y - self._look_y) * lerp
        self.user_yaw_deg += (self._target_yaw_deg - self.user_yaw_deg) * lerp

        t = self.time
        m = self.mood

        # Natural blink logic (only for open-eye expressions)
        is_blinking = False
        if m in (AgentMood.IDLE, AgentMood.THINKING, AgentMood.WORKING, AgentMood.TALKING):
            if t >= self._next_blink:
                self._blink_end = t + 0.13
                self._next_blink = t + random.uniform(2.6, 5.2)
            is_blinking = t < self._blink_end

        # Orbital speeds by mood
        orb_speed = {
            AgentMood.IDLE: 0.75,
            AgentMood.THINKING: 1.85,
            AgentMood.WORKING: 4.2,
            AgentMood.APPROVAL: 2.4,
            AgentMood.TALKING: 1.5,
            AgentMood.HAPPY: 2.6,
            AgentMood.ANNOYED: 3.6,
            AgentMood.DRAGGING: 3.0,
            AgentMood.SLEEPY: 0.25,
        }[m]
        self._orb_angle += dt * orb_speed
        self._ofuda_angle += dt * (3.2 if m == AgentMood.WORKING else 1.2)

        # Base breathing & floating motion
        bob_y = 0.032 * math.sin(t * 2.1)
        root_yaw = self.user_yaw_deg + 4.5 * math.sin(t * 0.75)
        root_roll = 1.8 * math.sin(t * 1.1)
        torso_pitch = 1.5 * math.sin(t * 2.1)

        head_yaw = self._look_x * 22.0 + 3.0 * math.sin(t * 0.9)
        head_pitch = -self._look_y * 14.0 + 2.0 * math.sin(t * 1.6)
        head_roll = 2.5 * math.sin(t * 0.85)

        arm_l_rot = (4.0 * math.sin(t * 1.8), 0.0, -10.0 - 3.0 * math.sin(t * 1.8))
        arm_r_rot = (-16.0 + 4.0 * math.cos(t * 1.8), 0.0, 12.0 + 3.0 * math.sin(t * 1.8))
        gohei_rot = (8.0 + 5.0 * math.sin(t * 2.2), 0.0, -12.0 + 4.0 * math.cos(t * 2.2))
        leg_l_rot = (4.0 * math.sin(t * 1.6), 0.0, -2.0)
        leg_r_rot = (-4.0 * math.sin(t * 1.6), 0.0, 2.0)
        ribbon_sway = 7.0 * math.sin(t * 2.3)

        expr = "neutral"
        show_ofuda = False

        if m == AgentMood.THINKING:
            expr = "thinking"
            bob_y = 0.045 * math.sin(t * 1.8) + 0.02
            head_roll = 12.0 + 2.5 * math.sin(t * 1.3)
            head_pitch = -6.0 + 2.0 * math.sin(t * 1.5)
            arm_l_rot = (-35.0, 12.0, -18.0)
            arm_r_rot = (-28.0, 0.0, 16.0)
            gohei_rot = (18.0 * math.sin(t * 2.4), 0.0, -18.0)

        elif m == AgentMood.WORKING:
            expr = "working"
            show_ofuda = True
            bob_y = 0.06 + 0.038 * math.sin(t * 4.5)
            torso_pitch = 6.0
            # Casting pose: right arm waves Gohei briskly, left hand forward
            arm_r_rot = (-68.0 + 18.0 * math.sin(t * 6.0), -12.0, 22.0 + 14.0 * math.cos(t * 6.0))
            gohei_rot = (22.0 + 20.0 * math.sin(t * 8.0), 0.0, -25.0 * math.cos(t * 6.0))
            arm_l_rot = (-48.0 + 8.0 * math.sin(t * 4.0), 15.0, -14.0)
            ribbon_sway = 16.0 * math.sin(t * 6.0)

        elif m == AgentMood.APPROVAL:
            expr = "approval"
            bob_y = 0.04 + 0.025 * math.sin(t * 3.5)
            head_roll = -8.0
            head_pitch = -4.0
            # Alert raise both hands slightly
            arm_l_rot = (-52.0, 10.0, -24.0)
            arm_r_rot = (-58.0, -10.0, 26.0)
            gohei_rot = (14.0 * math.sin(t * 5.0), 0.0, -10.0)

        elif m == AgentMood.TALKING:
            # Rhythmic anime mouth flap while streaming text
            expr = "talking" if int(t * 8.0) % 2 == 0 else "neutral"
            bob_y = 0.028 * abs(math.sin(t * 4.2))
            head_pitch += 4.0 * math.sin(t * 5.0)
            arm_l_rot = (-22.0 + 10.0 * math.sin(t * 4.2), 0.0, -16.0)
            arm_r_rot = (-30.0 + 12.0 * math.cos(t * 4.2), 0.0, 18.0)

        elif m == AgentMood.HAPPY:
            expr = "happy"
            hop = abs(math.sin(t * 6.5))
            bob_y = 0.085 * hop
            head_roll = 9.0 * math.sin(t * 4.5)
            arm_l_rot = (-45.0 - 15.0 * hop, 0.0, -32.0)
            arm_r_rot = (-50.0 - 15.0 * hop, 0.0, 32.0)
            leg_l_rot = (-12.0 * hop, 0.0, -4.0)
            leg_r_rot = (12.0 * hop, 0.0, 4.0)
            ribbon_sway = 14.0 * math.sin(t * 6.5)

        elif m == AgentMood.ANNOYED:
            expr = "annoyed"
            shake = math.sin(t * 24.0)
            bob_y = 0.02 * abs(math.sin(t * 10.0))
            root_roll = 4.0 * shake
            head_roll = -7.0 * shake
            arm_r_rot = (-72.0 + 20.0 * math.sin(t * 14.0), 0.0, 25.0)
            arm_l_rot = (-18.0, 0.0, -28.0)
            gohei_rot = (30.0 * math.sin(t * 14.0), 0.0, -20.0)
            ribbon_sway = 18.0 * shake

        elif m == AgentMood.DRAGGING:
            expr = "approval"
            bob_y = 0.0
            root_roll = 10.0 * math.sin(t * 7.5)
            arm_l_rot = (-70.0, 0.0, -38.0)
            arm_r_rot = (-70.0, 0.0, 38.0)
            leg_l_rot = (18.0 * math.sin(t * 9.0), 0.0, -8.0)
            leg_r_rot = (-18.0 * math.sin(t * 9.0), 0.0, 8.0)
            ribbon_sway = 20.0 * math.sin(t * 7.5)

        elif m == AgentMood.SLEEPY:
            expr = "blink"
            bob_y = 0.012 * math.sin(t * 1.1)
            head_pitch = 10.0 + 3.0 * math.sin(t * 1.1)
            head_roll = 8.0

        if is_blinking and expr in ("neutral", "thinking", "working"):
            expr = "blink"

        col, row = EXPRESSION_CELLS[expr]

        # Build node overrides
        ofuda_scale = 1.0 if show_ofuda else 0.0001
        orb_bob = 0.055 * math.sin(t * 2.8)
        orb_spin = (t * 95.0) % 360.0

        overrides = {
            "Reimu_Root": ((0.0, bob_y, 0.0), (0.0, root_yaw, root_roll), (1.0, 1.0, 1.0)),
            "Torso": ((0.0, 0.0, 0.0), (torso_pitch, 0.0, 0.0), (1.0, 1.0, 1.0)),
            "Head_Pivot": ((0.0, 0.0, 0.0), (head_pitch, head_yaw, head_roll), (1.0, 1.0, 1.0)),
            "Arm_L": ((0.0, 0.0, 0.0), arm_l_rot, (1.0, 1.0, 1.0)),
            "Arm_R": ((0.0, 0.0, 0.0), arm_r_rot, (1.0, 1.0, 1.0)),
            "Gohei": ((0.0, 0.0, 0.0), gohei_rot, (1.0, 1.0, 1.0)),
            "Leg_L": ((0.0, 0.0, 0.0), leg_l_rot, (1.0, 1.0, 1.0)),
            "Leg_R": ((0.0, 0.0, 0.0), leg_r_rot, (1.0, 1.0, 1.0)),
            "Ribbon_Tail_L": ((0.0, 0.0, 0.0), (8.0 + abs(ribbon_sway) * 0.4, 0.0, -ribbon_sway), (1.0, 1.0, 1.0)),
            "Ribbon_Tail_R": ((0.0, 0.0, 0.0), (8.0 + abs(ribbon_sway) * 0.4, 0.0, ribbon_sway), (1.0, 1.0, 1.0)),
            "Sidelock_L": ((0.0, 0.0, 0.0), (0.0, 0.0, -ribbon_sway * 0.35), (1.0, 1.0, 1.0)),
            "Sidelock_R": ((0.0, 0.0, 0.0), (0.0, 0.0, ribbon_sway * 0.35), (1.0, 1.0, 1.0)),
            "Orbs_Orbit": ((0.0, 0.0, 0.0), (0.0, math.degrees(self._orb_angle), 0.0), (1.0, 1.0, 1.0)),
            "YinYang_Orb_L": ((0.0, orb_bob, 0.0), (0.0, orb_spin, 12.0), (1.0, 1.0, 1.0)),
            "YinYang_Orb_R": ((0.0, -orb_bob, 0.0), (0.0, -orb_spin, -12.0), (1.0, 1.0, 1.0)),
            "Ofuda_Ring": (
                (0.0, 0.05 * math.sin(t * 4.0), 0.0),
                (12.0, math.degrees(self._ofuda_angle), 0.0),
                (ofuda_scale, ofuda_scale, ofuda_scale),
            ),
        }

        return PoseFrame(
            overrides=overrides,
            expression=expr,
            atlas_col=col,
            atlas_row=row,
            orb_emissive=STATE_ORBS_TINT[m.value],
            show_ofuda=show_ofuda,
        )
