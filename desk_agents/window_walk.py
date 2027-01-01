"""Clawd's window-relative walk, with pixel-aligned climbing and sitting poses."""
from dataclasses import dataclass
import math

import cairo


@dataclass(frozen=True)
class Ledge:
    left: float
    right: float
    top: float
    bottom: float
    pixel: int
    inset: bool

    @classmethod
    def select(cls, snap, canvas_width):
        if not snap or snap.fullscreen:
            return None
        # Compact on tiled desktops, preserving integer pixel blocks.
        for x, y, w, h, active in sorted(snap.windows, key=lambda w: not w[4]):
            left, right = max(4, x), min(snap.width - 4, x + w)
            bottom = min(snap.height - 4, y + h)
            safe = max(4, snap.reserved_top)
            # Grow on roomy windows, retaining the compact inset on tiled ones.
            available = min((right-left)//24, (bottom-max(safe, y))//18)
            p = max(2, min(int(available), canvas_width // 32))
            if y - safe < 9 * p:
                p = min(p, max(3, int((y-safe)//9)))
            inset = y - safe < 9 * p
            top = max(safe, y) + 9 * p if inset else y
            if right - left >= 24 * p and bottom - top >= 18 * p:
                return cls(left, right, top, bottom, p, inset)
        return None


class WindowWalk:
    """Patrol a U-shaped path. A missing window releases the sprite to gravity."""
    def __init__(self):
        self.stage = 'approach'
        self.direction = 1
        self.rest = 0.0
        self.moving = False
        self.phase = 0.0
        self.ledge = None
        self.mode = None
        self.angle = 0
        self.pixel = 3

    def advance(self, ledge, mode, cx, cy, dt):
        p = self.pixel = ledge.pixel
        left, right = ledge.left + 8*p, ledge.right - 8*p
        mid = (left + right) / 2
        if mode != self.mode or self.ledge != ledge:
            self.mode, self.ledge = mode, ledge
            self.direction = 1 if cx < mid else -1
            self.stage = 'seat' if mode == 'sit' else 'approach'
            self.rest = 0
        dt = max(0, min(dt, 0.4 if self.stage == "seat" and self.rest else 0.1))
        start, end = (left, right) if self.direction == 1 else (right, left)
        y = ledge.top - 4.5*p
        low = ledge.bottom - 9*p
        high = ledge.top + 9*p
        # Grip the inside of the vertical frame so a tiled neighbour stays clear.
        wall = start - self.direction * 3.5*p
        far_wall = end + self.direction * 3.5*p
        seat = mid if mode == 'walk' else left + (right - left) * 0.68
        targets = {
            'approach': (start, max(high, min(low, cy)), 'grip'),
            'grip': (wall, max(high, min(low, cy)), 'climb'),
            'climb': (wall, high, 'corner'),
            'corner': (start, y, 'cross'),
            'cross': (seat, y, 'seat'),
            'seat': (seat, y + 2*p, 'stand'),
            'stand': (seat, y, 'leave'),
            'leave': (end, y, 'turn'),
            'turn': (end, high, 'lower'),
            'lower': (far_wall, high, 'descend'),
            'descend': (far_wall, low, 'climb'),
        }
        tx, ty, following = targets[self.stage]
        self.angle = 90 * self.direction if self.stage in ('grip', 'climb') else (
            -90 * self.direction if self.stage in ('lower', 'descend') else 0
        )
        distance = math.hypot(tx-cx, ty-cy)
        speed = 112 if self.stage not in ('approach', 'seat') else max(110, min(600, distance*3))
        self.moving = distance > 0.5
        if self.moving:
            travel = min(distance, dt * speed)
            self.phase += travel / (p * 4)
            return cx + (tx-cx)*travel/distance, cy + (ty-cy)*travel/distance
        if self.stage == 'seat':
            self.rest += dt
            if mode == 'sit' or self.rest < 9:
                return tx, ty
            self.rest = 0
        if self.stage == 'descend':
            self.direction *= -1
        self.stage = following
        return tx, ty

    def draw(self, cr, engine, width, height):
        p = self.pixel
        cr.save()
        cr.translate(round(width/2), round(height/2))
        cr.rotate(math.radians(self.angle))
        cr.scale(p, p)
        cr.translate(-9, -7.5)
        translucent = engine._cur_opacity < 0.999
        if translucent:
            cr.rectangle(0, 2, 18, 11)
            cr.clip()
            cr.push_group()
        # Reuse the original face, replacing only the legs with alternating steps.
        if engine.mood.value == 'sleepy':
            cr.set_source_surface(engine.surfaces['sleepy'], 0, 0)
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
            cr.paint()
            if translucent:
                cr.pop_group_to_source()
                cr.paint_with_alpha(engine._cur_opacity)
            cr.restore()
            return
        face = 'blink' if engine.time < engine._blink_end else 'eyeless'
        cr.set_source_surface(engine.surfaces[face], 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.rectangle(1, 3, 16, 7)
        cr.fill()
        if face == 'eyeless':
            # Undo the ledge rotation so the eyes follow the screen-space pointer.
            angle = math.radians(self.angle)
            dx = engine.eye_dx * math.cos(angle) + engine.eye_dy * math.sin(angle)
            dy = engine.eye_dy * math.cos(angle) - engine.eye_dx * math.sin(angle)
            cr.set_source_rgb(0.122, 0.102, 0.090)
            for x in (5, 12):
                cr.rectangle(x + 0.75*dx, 5 + 0.55*dy, 1, 2)
            cr.fill()
        sitting = self.stage == 'seat' and not self.moving
        beat = int(engine.time * 2 if sitting else self.phase) % 2
        cr.set_source_rgb(0.70, 0.32, 0.21)
        for i, x in enumerate((4, 6, 11, 13)):
            raised = (i + beat) % 2
            cr.rectangle(x, 10, 1, 2-raised)
            if sitting:
                cr.rectangle(x + (-1 if i < 2 else 1), 11-raised, 1, 1)
        cr.fill()
        if translucent:
            cr.pop_group_to_source()
            cr.paint_with_alpha(engine._cur_opacity)
        cr.restore()
