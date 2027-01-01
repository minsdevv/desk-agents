"""Original Matcha Sprout companion, rendered in logical coordinates."""
from math import sin, cos, hypot

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath, QLinearGradient


def draw(widget, t, gaze, dragging, focusing, happy):
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(widget.width()/140, widget.height()/140)
    ink = QColor("#233f32")
    outline = QPen(ink, 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    def oval(x, y, w, h, color, border=False):
        p.setPen(outline if border else Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(x, y, w, h))

    dx, dy = gaze
    length = max(hypot(dx, dy), 100)
    dx, dy = dx/length, dy/length
    bob = sin(t*3.4)
    lift = 10 if dragging else 9*abs(sin(7*t)) if happy else 1.8*bob
    oval(31, 120, 78, 9, "#40253521")
    p.translate(70, 83-lift)
    p.rotate(8*sin(t*6) if dragging else 3*dx)
    p.translate(-70, -83)
    for side in (-1, 1):
        oval(60+side*21, 109+side*2*bob, 20, 14, "#e2a458", True)
    p.save()
    p.translate(70, 55)
    p.rotate(6*sin(t*3-0.8))
    p.setPen(outline)
    p.drawLine(0, 0, 0, -24)
    for side, color in ((-1, "#789d4f"), (1, "#afcf68")):
        leaf = QPainterPath(QPointF(0, -19))
        leaf.cubicTo(2*side, -37, 15*side, -42, 34*side, -41)
        leaf.cubicTo(30*side, -21, 17*side, -16, 0, -19)
        p.setBrush(QColor(color))
        p.drawPath(leaf)
        p.drawLine(0, -19, 17*side, -30)
    p.restore()
    p.setPen(outline)
    shade = QLinearGradient(0, 44, 0, 117)
    shade.setColorAt(0, QColor("#edf7bc"))
    shade.setColorAt(1, QColor("#95bc67"))
    p.setBrush(shade)
    p.drawRoundedRect(QRectF(20, 43-bob, 100, 73+bob), 35, 35)
    oval(33, 53-bob, 21, 7, "#99ffffff")
    for side in (-1, 1):
        x = 70 + 21*side + 4*dx
        y = 78 + 4*dy
        oval(x-8+side*8, y+9, 15, 7, "#f4a48b")
        if t % 4.6 < .17 or happy:
            p.setPen(outline)
            p.drawArc(QRectF(x-5, y-2, 10, 7), 0, 180*16)
        else:
            oval(x-4, y-7, 8, 14, "#233f32")
            oval(x-2, y-5, 3, 4, "#fffced")
        if focusing:
            p.setPen(outline)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), 14, 13)
    p.setPen(outline)
    if focusing:
        p.drawLine(63+4*dx, y, 77+4*dx, y)
    if dragging:
        oval(66, 87, 8, 10, "#233f32")
    else:
        p.drawArc(QRectF(63, 82, 14, 12), 195*16, 150*16)
    p.end()
