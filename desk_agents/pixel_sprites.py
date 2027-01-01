"""Crisp retro pixel-art buddy sprites (Claude-Code Clawd style, 16x16 - 18x18 grids).

Rendered with nearest-neighbor scaling (cairo.FILTER_NEAREST) for razor-sharp
tiny desktop companions (~80-110px) using minimal RAM and <1% CPU.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

import cairo

RGBA = Tuple[int, int, int, int]

# Shared expressive palette tokens
_BASE_PALETTE: Dict[str, RGBA] = {
    ".": (0, 0, 0, 0),          # transparent
    "K": (36, 22, 26, 255),     # warm dark ink outline
    "W": (252, 249, 246, 255),  # crisp white
    "w": (224, 220, 226, 255),  # shaded white
    "S": (255, 230, 212, 255),  # anime peach skin
    "s": (236, 198, 178, 255),  # shaded skin
    "P": (255, 148, 162, 255),  # rosy blush
    # Reimu colors
    "R": (222, 42, 56, 255),    # Hakurei crimson
    "r": (168, 24, 38, 255),    # deep crimson shade
    "H": (78, 42, 38, 255),     # mahogany hair
    "h": (54, 28, 26, 255),     # dark hair shade
    "E": (176, 36, 48, 255),    # Reimu ruby eye
    "Y": (250, 206, 62, 255),   # golden yellow ascot / star
    "G": (172, 118, 68, 255),   # gohei wood
    # Cirno colors
    "C": (118, 206, 255, 255),  # sky-blue hair
    "c": (64, 152, 232, 255),   # medium blue bow/dress
    "B": (46, 116, 210, 255),   # deep blue dress
    "I": (196, 244, 255, 255),  # bright ice crystal wing
    "i": (110, 214, 250, 255),  # ice wing shade
    # Clawd (authentic Claude Code Desktop palette — Anthropic coral-terracotta #D97757)
    "O": (217, 119, 87, 255),   # exact Claude terracotta #D97757
    "o": (191, 96, 65, 255),    # clean underside/leg shade #BF6041
    "L": (232, 142, 112, 255),  # soft top bevel #E88E70
    "Z": (31, 26, 23, 255),     # crisp dark espresso eye #1F1A17
    # Marisa colors
    "M": (44, 38, 58, 255),     # witch hat/dress dark indigo
    "m": (76, 66, 98, 255),     # witch hat highlight
    "D": (250, 214, 96, 255),   # blonde hair
    "d": (216, 170, 58, 255),   # blonde shade
}


def _grid_to_surface(rows: List[str], palette: Dict[str, RGBA] = _BASE_PALETTE) -> cairo.ImageSurface:
    h = len(rows)
    w = max(len(r) for r in rows)
    buf = bytearray(w * h * 4)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            r, g, b, a = palette.get(ch, (0, 0, 0, 0))
            idx = (y * w + x) * 4
            # Premultiplied BGRA for Cairo ARGB32 little-endian
            if a == 255:
                buf[idx] = b
                buf[idx + 1] = g
                buf[idx + 2] = r
                buf[idx + 3] = 255
            elif a > 0:
                buf[idx] = (b * a) // 255
                buf[idx + 1] = (g * a) // 255
                buf[idx + 2] = (r * a) // 255
                buf[idx + 3] = a
    return cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)


# ---------------------------------------------------------------------------
# 1. CLAWD — Authentic Claude Code Desktop mascot (18x14 wide silhouette)
#    Wide flat coral-terracotta block (#D97757), clean side arms, wide-set
#    dark vertical eyes, and 4 short paired legs directly beneath the body.
# ---------------------------------------------------------------------------
_CLAWD_IDLE = [
    "..................",
    "..................",
    "..................",
    "...LLLLLLLLLLLL...",
    "...OOOOOOOOOOOO...",
    "...OOZOOOOOOZOO...",
    ".OOOOZOOOOOOZOOOO.",
    ".OOOOOOOOOOOOOOOO.",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "....o.o....o.o....",
    "....o.o....o.o....",
    "..................",
    "..................",
]
_CLAWD_WORKING = [
    "........YY........",
    "......Y.YY.Y......",
    "........YY........",
    "...LLLLLLLLLLLL...",
    ".OOOOOOOOOOOOOOOO.",
    ".OOOOZOOOOOOZOOOO.",
    "...OOZOOOOOOZOO...",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "...o..o....o..o...",
    "...o..o....o..o...",
    "..................",
    "..................",
    "..................",
]
_CLAWD_HAPPY = [
    "..................",
    "..................",
    ".OO............OO.",
    ".OOLLLLLLLLLLLLOO.",
    "...OOOOOOOOOOOO...",
    "...OOZOOOOOOZOO...",
    "...OZOZOOOOZOZO...",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "....o.o....o.o....",
    "..................",
    "..................",
    "..................",
    "..................",
]
_CLAWD_EYELESS = [
    "..................",
    "..................",
    "..................",
    "...LLLLLLLLLLLL...",
    "...OOOOOOOOOOOO...",
    "...OOOOOOOOOOOO...",
    ".OOOOOOOOOOOOOOOO.",
    ".OOOOOOOOOOOOOOOO.",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "....o.o....o.o....",
    "....o.o....o.o....",
    "..................",
    "..................",
]
_CLAWD_BLINK = [
    "..................",
    "..................",
    "..................",
    "...LLLLLLLLLLLL...",
    "...OOOOOOOOOOOO...",
    "...OOOOOOOOOOOO...",
    ".OOZZZOOOOOOZZZOO.",
    ".OOOOOOOOOOOOOOOO.",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "....o.o....o.o....",
    "....o.o....o.o....",
    "..................",
    "..................",
]
_CLAWD_SLEEPY = [
    "..................",
    "..................",
    "..................",
    "..................",
    "..................",
    "......LLLLLL......",
    "....LLOOOOOOLL....",
    "...LOOOOOOOOOOL...",
    "...OOZZOOOOZZOO...",
    "..oOOOOOOOOOOOOo..",
    "...oooOOOOOOooo...",
    "....oooooooooo....",
    "..................",
    "..................",
]
_CLAWD_ANNOYED = [
    "...............R..",
    "..............R.R.",
    "...............R..",
    "...LLLLLLLLLLLL...",
    "...OOOOOOOOOOOO...",
    "...OZOOOOOOOOZO...",
    ".OOOOZOOOOOOZOOOO.",
    ".OOOZOOOOOOOOZOOO.",
    "...OOOOOOOOOOOO...",
    "...oooooooooooo...",
    "....o.o....o.o....",
    "....o.o....o.o....",
    "..................",
    "..................",
]


# ---------------------------------------------------------------------------
# 2. REIMU PIXEL — Tiny 16x18 Hakurei Reimu with giant red bow & Gohei
# ---------------------------------------------------------------------------
_REIMU_IDLE = [
    "..KKK......KKK..",
    ".KRRRK.KK.KRRRK.",
    ".KRRRKRRRRKRRRK.",
    "..KKKHHHHHHKKK..",
    "...KHHHHHHHHK...",
    "..KHHSSSSSSHHK..",
    "..KHSEWSSWESHk..",
    "..KHSPSKKPSHSK..",
    "..KWHSSSSSSHWK..",
    "..KWWKWWWWKWWK..",
    ".KWWWRWYYWRWWWK.",
    ".KWWWRRRRRRWWWK.",
    ".KGGKRRRRRRKWWK.",
    "..G.KRRRRRRK....",
    "..W.KWWWWWWK....",
    "....KWW..WWK....",
    "....KKK..KKK....",
    "................",
]
_REIMU_WORKING = [
    ".WKKK......KKK..",
    "WGKRRK.KK.KRRRK.",
    ".GKRRKRRRRKRRRK.",
    ".GKKKHHHHHHKKK..",
    "..GKHHHHHHHHK...",
    "..KHHSSSSSSHHK..",
    "..KHKESSSSKESK..",
    "..KHSPSKKPSHSK..",
    "..KWHSSSSSSHWK..",
    ".KWWWKWWWWKWWWK.",
    ".KWWWRWYYWRWWWK.",
    "..KKKRRRRRRKKK..",
    "....KRRRRRRK....",
    "...KRRRRRRRRK...",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KKK..KKK....",
    "................",
]
_REIMU_HAPPY = [
    "..KKK......KKK..",
    ".KRRRK.KK.KRRRK.",
    ".KRRRKRRRRKRRRK.",
    "..KKKHHHHHHKKK..",
    "...KHHHHHHHHK...",
    "..KHHSSSSSSHHK..",
    "..KHK.KSSK.KHK..",
    "..KHSPPKKPPSHK..",
    ".KWWHSSSSSSHWWK.",
    ".KWWWKWWWWKWWWK.",
    "..KKKRWYYWRKKK..",
    "....KRRRRRRK....",
    "...KRRRRRRRRK...",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KKK..KKK....",
    "................",
    "................",
]
_REIMU_ANNOYED = [
    "..KKK......KKKR.",
    ".KRRRK.KK.KRRRK.",
    ".KRRRKRRRRKRRRK.",
    "..KKKHHHHHHKKK..",
    "...KHHHHHHHHK...",
    "..KHHSSSSSSHHK..",
    "..KHK.KSSK.KHK..",
    "..KHSPKKKKPSHK..",
    "..KWHSSSSSSHWK..",
    ".KWWWKWWWWKWWWK.",
    ".KWWWRWYYWRWWWK.",
    ".KGGKRRRRRRKWWK.",
    "..G.KRRRRRRK....",
    "..W.KWWWWWWK....",
    "....KWW..WWK....",
    "....KKK..KKK....",
    "................",
    "................",
]


# ---------------------------------------------------------------------------
# 3. CIRNO PIXEL — Tiny 18x16 Ice Fairy ⑨ with 6 glowing pixel ice wings!
# ---------------------------------------------------------------------------
_CIRNO_IDLE = [
    ".....KKK..KKK.....",
    "....KcccKKcccK....",
    "....KCCCCCCCCK....",
    "...KCCCCCCCCCCK...",
    "II.KCCSSSSSSCCK.II",
    ".IIKCSBWSSWBSCKII.",
    "..IKCSPSKKPSCSKI..",
    "II.KCCSSSSSSCCK.II",
    ".II.KWWWRRWWWK.II.",
    "..I.KWBBBBBBWK.I..",
    "II..KBBBBBBBBK..II",
    ".I..KBBBBBBBBK..I.",
    "....KWWWWWWWWK....",
    ".....KWW..WWK.....",
    ".....KBB..BBK.....",
    "..................",
]
_CIRNO_WORKING = [
    ".....KKK..KKK..I..",
    "....KcccKKcccK.II.",
    "....KCCCCCCCCK....",
    "...KCCCCCCCCCCK...",
    "II.KCCSSSSSSCCK.II",
    ".IIKCSBKSSKBSCKII.",
    "..IKCSPSKKPSCSKI..",
    "II.KCCSSSSSSCCK.II",
    "KWW.KWWWRRWWWK.II.",
    ".K..KWBBBBBBWK.I..",
    "II..KBBBBBBBBK..II",
    ".I..KBBBBBBBBK..I.",
    "....KWWWWWWWWK....",
    "....KWW....WWK....",
    "....KBB....BBK....",
    "..................",
]
_CIRNO_HAPPY = [
    ".....KKK..KKK.....",
    "....KcccKKcccK....",
    "....KCCCCCCCCK....",
    "...KCCCCCCCCCCK...",
    "II.KCCSSSSSSCCK.II",
    ".IIKCK.KSSK.KCKII.",
    "..IKCSPPKKPPSCKI..",
    "IIKWCCSSSSSSCCWKII",
    ".IKWWKWWRRWWKWWKI.",
    "..I..KBBBBBBK..I..",
    "II..KBBBBBBBBK..II",
    ".I..KWWWWWWWWK..I.",
    ".....KWW..WWK.....",
    ".....KBB..BBK.....",
    "..................",
    "..................",
]
_CIRNO_ANNOYED = [
    ".....KKK..KKK.....",
    "....KcccKKcccK....",
    "....KCCCCCCCCK....",
    "...KCCCCCCCCCCK...",
    "II.KCCSSSSSSCCK.II",
    ".IIKCK.KSSK.KCKII.",
    "..IKCSPKKKKPSCKI..",
    "II.KCCSSSSSSCCK.II",
    "KWW.KWWWRRWWWK.WWK",
    ".II.KWBBBBBBWK.II.",
    "..I.KBBBBBBBBK.I..",
    "....KWWWWWWWWK....",
    "....KWW....WWK....",
    "....KBB....BBK....",
    "..................",
    "..................",
]


# ---------------------------------------------------------------------------
# 4. MARISA PIXEL — Tiny 16x17 Kirisame Marisa with big witch hat & star!
# ---------------------------------------------------------------------------
_MARISA_IDLE = [
    "......KKKK......",
    ".....KMMMMK.....",
    "....KMMMMMMK....",
    "...KMMWWWWMMK...",
    ".KKMMMMMMMMMMKK.",
    "KMMKDDDDDDDDKMMK",
    "..KDDSSSSSSDDK..",
    "..KDSYKSSKYSDK..",
    "..KDSPSKKPSDSK..",
    "..KDDSSSSSSDDK..",
    "...KDWWWWWWK....",
    "..KMMMWWWWMMMK..",
    "..KMMMWWWWMMMK..",
    "..KMMMWWWWMMMK..",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KMM..MMK....",
]
_MARISA_WORKING = [
    "......KKKK...Y..",
    ".....KMMMMK.YYY.",
    "....KMMMMMMK.Y..",
    "...KMMWWWWMMK...",
    ".KKMMMMMMMMMMKK.",
    "KMMKDDDDDDDDKMMK",
    "..KDDSSSSSSDDK..",
    "..KDKYSSSSKYSK..",
    "..KDSPSKKPSDSK..",
    "..KDDSSSSSSDDK..",
    ".KMMMWWWWWWWMMK.",
    "..KMMMWWWWMMMK..",
    "..KMMMWWWWMMMK..",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KMM..MMK....",
    "................",
]
_MARISA_HAPPY = [
    "......KKKK......",
    ".....KMMMMK.....",
    "....KMMMMMMK....",
    "...KMMWWWWMMK...",
    ".KKMMMMMMMMMMKK.",
    "KMMKDDDDDDDDKMMK",
    "..KDDSSSSSSDDK..",
    "..KDK.KSSK.KDK..",
    "..KDSPPKKPPSDK..",
    ".KMMDDDDDDDDMMK.",
    "..KMMMWWWWMMMK..",
    "..KMMMWWWWMMMK..",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KMM..MMK....",
    "................",
    "................",
]
_MARISA_ANNOYED = [
    "......KKKK......",
    ".....KMMMMK.....",
    "....KMMMMMMK....",
    "...KMMWWWWMMK...",
    ".KKMMMMMMMMMMKK.",
    "KMMKDDDDDDDDKMMK",
    "..KDDSSSSSSDDK..",
    "..KDK.KSSK.KDK..",
    "..KDSPKKKKPSDK..",
    "..KDDSSSSSSDDK..",
    "..KMMMWWWWMMMK..",
    "..KMMMWWWWMMMK..",
    "...KWWWWWWWWK...",
    "....KWW..WWK....",
    "....KMM..MMK....",
    "................",
    "................",
]


# ---------------------------------------------------------------------------
# 5. YINYANG MINI — Ultra-compact 14x14 floating pixel Yin-Yang spirit orb!
# ---------------------------------------------------------------------------
_YINYANG_IDLE = [
    "....KKKKKK....",
    "..KKWWWRRRKK..",
    ".KWWWWWRRRRRK.",
    ".KWWWWWRWRRRK.",
    "KWWWWWWWRRRRRK",
    "KWWWWWWRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWRWRRRRRRRK",
    ".KWWWRRRRRRRK.",
    ".KWWWWWRRRRRK.",
    "..KKWWWRRRKK..",
    "....KKKKKK....",
]
_YINYANG_HAPPY = [
    "....KKKKKK....",
    "..KKWWWRRRKK..",
    ".KWWWWWRRRRRK.",
    ".KWK.WWRRK.RK.",
    "KWWWWWWWRRRRRK",
    "KWWPWWWWRRPRRK",
    "KWWWWWWKRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWRWRRRRRRRK",
    ".KWWWRRRRRRRK.",
    ".KWWWWWRRRRRK.",
    "..KKWWWRRRKK..",
    "....KKKKKK....",
]
_YINYANG_WORKING = [
    "....KKYYKK....",
    "..KKWWWRRRKK..",
    ".KWWWWWRRRRRK.",
    ".KWWWWWRWRRRK.",
    "YKWWWWWWRRRRYK",
    "YKWWWWWRRRRRYK",
    "KWWWWWRRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWRWRRRRRRRK",
    ".KWWWRRRRRRRK.",
    ".KWWWWWRRRRRK.",
    "..KKWWWRRRKK..",
    "....KKYYKK....",
    "..............",
]
_YINYANG_ANNOYED = [
    "....KKKKKK..R.",
    "..KKWWWRRRKK..",
    ".KWWWWWRRRRRK.",
    ".KWK.WWRRK.RK.",
    "KWWWKWWWRKRRRK",
    "KWWWWKKKKRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWWWRRRRRRRK",
    "KWWWRWRRRRRRRK",
    ".KWWWRRRRRRRK.",
    ".KWWWWWRRRRRK.",
    "..KKWWWRRRKK..",
    "....KKKKKK....",
    "..............",
]


PIXEL_GRIDS: Dict[str, Dict[str, List[str]]] = {
    "clawd": {
        "idle": _CLAWD_IDLE,
        "eyeless": _CLAWD_EYELESS,
        "blink": _CLAWD_BLINK,
        "sleepy": _CLAWD_SLEEPY,
        "working": _CLAWD_WORKING,
        "working_eyeless": [row.replace("Z", "O") for row in _CLAWD_WORKING],
        "happy": _CLAWD_HAPPY,
        "annoyed": _CLAWD_ANNOYED,
    },
    "reimu": {
        "idle": _REIMU_IDLE,
        "working": _REIMU_WORKING,
        "happy": _REIMU_HAPPY,
        "annoyed": _REIMU_ANNOYED,
    },
    "cirno": {
        "idle": _CIRNO_IDLE,
        "working": _CIRNO_WORKING,
        "happy": _CIRNO_HAPPY,
        "annoyed": _CIRNO_ANNOYED,
    },
    "marisa": {
        "idle": _MARISA_IDLE,
        "working": _MARISA_WORKING,
        "happy": _MARISA_HAPPY,
        "annoyed": _MARISA_ANNOYED,
    },
    "yinyang": {
        "idle": _YINYANG_IDLE,
        "working": _YINYANG_WORKING,
        "happy": _YINYANG_HAPPY,
        "annoyed": _YINYANG_ANNOYED,
    },
}


def load_pixel_surfaces(char_id: str) -> Dict[str, cairo.ImageSurface]:
    grids = PIXEL_GRIDS.get(char_id) or PIXEL_GRIDS["clawd"]
    return {pose: _grid_to_surface(rows) for pose, rows in grids.items()}
