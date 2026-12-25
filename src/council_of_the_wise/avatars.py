"""Each seat's avatar: a small pixel portrait drawn from its name, the same every time.

The name's hash picks the look: hair, eyes, skin, clothes, and whether it wears a hard hat.
Nothing is fetched and no model is asked, so a moot's seats get faces at no cost and offline. The
portrait is a PNG made here with the standard library, and the bench sends it to the page as a data
URI.
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from dataclasses import dataclass
from functools import cache

SIZE = 48  # pixels a side; the page shows it at this size, and at half beside a turn

# Each set is (base, shade, light). Hair and eyes share one, so a face's colors agree.
HAIRS = (
    ("#3ec9c9", "#1f7f93", "#a8f2ec"),  # teal
    ("#ff7eb6", "#c2477f", "#ffc6e0"),  # pink
    ("#9b7bff", "#5a3fc0", "#d2c4ff"),  # violet
    ("#c0703a", "#7a3f1e", "#f0b07a"),  # chestnut
    ("#f2d16b", "#b8902e", "#fff2b8"),  # blond
    ("#4a4f63", "#262a38", "#8d93a8"),  # black
    ("#e8564a", "#a02e2a", "#ffa094"),  # red
)
SKINS = (  # (base, shade, deep)
    ("#ffe2cc", "#f5b89a", "#d98f74"),
    ("#f3c9a0", "#dba278", "#b8775a"),
    ("#d49a6a", "#b07a4f", "#8a5a3a"),
    ("#9c6644", "#7d4f33", "#5e3925"),
)
CLOTHES = (  # (base, shade, light)
    ("#ff7a1a", "#c4500a", "#ffb26b"),  # orange
    ("#b6e83a", "#7aa81c", "#dcff8a"),  # lime
    ("#ff4f8b", "#c42a62", "#ff9dbd"),  # rose
    ("#29d3e6", "#1592a8", "#9df2fb"),  # cyan
    ("#8c7bff", "#5b4bd0", "#c6bdff"),  # iris
)
FIXED = {
    "K": "#1c1530",  # outline
    "Y": "#ffd23f",
    "y": "#f0a500",
    "z": "#b86e00",
    "w": "#fff7c2",  # hard hat
    "e": "#ffffff",
    "E": "#ffffff",
    "P": "#251a40",  # eye white, highlight, pupil
    "R": "#ff8fa0",
    "M": "#7a2e3e",
    "T": "#ff7f8f",  # blush, mouth, tongue
    "W": "#eef3ff",
    "L": "#b8c4d8",  # reflective stripes
    "B": "#3a6fd8",
    "b": "#284ea0",  # shirt
}


@dataclass(frozen=True)
class Looks:
    """What a name's hash picked."""

    hair: int
    eyes: int
    skin: int
    clothes: int
    hat: bool
    stripes: bool


def looks(name: str) -> Looks:
    """The look a name gets: the same for the same name, on any machine."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return Looks(
        hair=digest[0] % len(HAIRS),
        eyes=digest[1] % len(HAIRS),
        skin=digest[2] % len(SKINS),
        clothes=digest[3] % len(CLOTHES),
        hat=digest[4] % 2 == 0,
        stripes=digest[5] % 3 != 0,
    )


class _Grid:
    """A square of palette codes, '.' for nothing."""

    def __init__(self) -> None:
        self.cells = [["."] * SIZE for _ in range(SIZE)]

    def put(self, x: int, y: int, code: str) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            self.cells[y][x] = code

    def get(self, x: int, y: int) -> str:
        return self.cells[y][x] if 0 <= x < SIZE and 0 <= y < SIZE else "."

    def span(self, y: int, x0: int, x1: int, code: str) -> None:
        for x in range(x0, x1 + 1):
            self.put(x, y, code)


CENTER = 23.5  # between columns 23 and 24
CHIN = {28: 11, 29: 10, 30: 10, 31: 9, 32: 8, 33: 7, 34: 6, 35: 5, 36: 3, 37: 1}


def _body(grid: _Grid, stripes: bool) -> None:
    """Shoulders in a vest, open at the front on a shirt."""
    for y in range(39, SIZE):
        half = min(19, 10 + (y - 39) * 3)
        grid.span(y, int(CENTER - half + 0.5), int(CENTER + half - 0.5), "O")
    for y in range(39, SIZE):
        w = max(1, 6 - (y - 39) // 2) if y < 44 else 2
        grid.span(y, 24 - w, 23 + w, "B")
        grid.put(24 - w - 1, y, "o")
        grid.put(23 + w + 1, y, "o")
    if stripes:
        for y, code in ((43, "W"), (44, "L")):
            for x in range(SIZE):
                if grid.get(x, y) == "O":
                    grid.put(x, y, code)
    for y in range(39, SIZE):
        row = [x for x in range(SIZE) if grid.get(x, y) in "OWL"]
        if row and grid.get(row[-1], y) == "O":
            grid.put(row[-1], y, "o")
            grid.put(row[-1] - 1, y, "o")
        if row and grid.get(row[0] + 1, y) == "O":
            grid.put(row[0] + 1, y, "V")


def _face(grid: _Grid) -> None:
    """Neck, then a face wide at the cheeks and pointed at the chin."""
    for y in range(35, 40):
        grid.span(y, 20, 27, "t" if y <= 36 else "s")
    for y in range(14, 38):
        half = CHIN.get(y, 11)
        x0, x1 = int(CENTER - half + 0.5), int(CENTER + half - 0.5)
        grid.span(y, x0, x1, "S")
        grid.put(x1, y, "s")


def _hair(grid: _Grid, hat: bool) -> None:
    """Side locks to the jaw, spiky bangs, and the crown when no hat covers it."""
    if not hat:
        for y in range(4, 14):
            dy = (14 - y) / 10
            half = 13 * max(0.0, 1 - dy * dy) ** 0.5
            grid.span(y, int(CENTER - half + 0.5), int(CENTER + half - 0.5), "H")
        for x, y in ((22, 3), (23, 2), (24, 3), (29, 4), (30, 3)):  # a tuft or two on top
            grid.put(x, y, "H")
    for y in range(14, 34):
        taper = max(0, (y - 26) // 3)
        grid.span(y, 10, 13 - taper, "H")
        grid.span(y, 34 + taper, 37, "H")
        grid.put(10, y, "h")
        grid.put(37, y, "h")
    for y in (14, 15, 16):
        grid.span(y, 11, 36, "H")
    for x, length in ((12, 4), (16, 6), (20, 3), (23, 5), (27, 3), (31, 6), (35, 4)):
        for d in range(length):
            w = max(0, 2 - d // 2)
            grid.span(17 + d, x - w, x + w, "H")
    shine_row = 15 if hat else 8
    for x in (14, 15, 17, 18, 21, 22, 25, 26, 29, 30, 33):
        if grid.get(x, shine_row) == "H":
            grid.put(x, shine_row, "j")
    for y in range(SIZE):
        for x in range(SIZE):
            if grid.get(x, y) == "H" and grid.get(x, y + 1) in "Ss":
                grid.put(x, y, "h")
    for y in range(SIZE - 1, 0, -1):
        for x in range(SIZE):
            if grid.get(x, y) == "S" and grid.get(x, y - 1) in "Hh":
                grid.put(x, y, "s")


def _hard_hat(grid: _Grid) -> None:
    for y in range(2, 13):
        dy = (12.5 - y) / 10.5
        half = 13 * max(0.0, 1 - dy * dy) ** 0.5
        x0, x1 = int(CENTER - half + 0.5), int(CENTER + half - 0.5)
        for x in range(x0, x1 + 1):
            across = (x - x0) / max(1, x1 - x0)
            if across < 0.18 and y < 9:
                code = "w"
            elif across < 0.62:
                code = "Y"
            else:
                code = "y" if across < 0.86 else "z"
            grid.put(x, y, code)
    grid.span(12, 7, 40, "y")
    grid.span(13, 6, 41, "z")
    grid.put(9, 12, "Y")
    grid.put(10, 12, "Y")


def _eye(grid: _Grid, x0: int, *, right: bool) -> None:
    """A big eye: a heavy upper lash, the iris dark to light, a pupil and two highlights."""
    corner = x0 + 7 if right else x0 - 1
    grid.span(21, x0 + 1, x0 + 5, "K")
    grid.span(22, x0, x0 + 6, "K")
    grid.put(corner, 21, "K")
    grid.put(corner, 20, "K")
    for y in range(23, 29):
        grid.span(y, x0, x0 + 6, "e")
        for x in range(x0 + 1, x0 + 6):
            grid.put(x, y, "i" if y < 25 else "I" if y < 27 else "l")
    for y in range(24, 27):
        grid.span(y, x0 + 2, x0 + 4, "P")
    glint = x0 + 4 if right else x0 + 1
    for x, y in ((glint, 23), (glint + 1, 23), (glint, 24), (glint + 1, 24)):
        grid.put(x, y, "E")
    grid.put(x0 + 2 if right else x0 + 4, 27, "E")
    grid.span(29, x0 + 1, x0 + 5, "t")
    grid.put(x0, 28, "S")
    grid.put(x0 + 6, 28, "S")


def _features(grid: _Grid) -> None:
    _eye(grid, 14, right=False)
    _eye(grid, 27, right=True)
    grid.span(19, 15, 17, "h")  # brows, between the bangs
    grid.span(19, 30, 32, "h")
    grid.put(24, 31, "t")  # nose
    grid.span(33, 22, 25, "M")
    grid.span(34, 23, 24, "T")
    for x in (14, 29):  # blush lines
        for i in range(3):
            grid.put(x + i * 2, 31, "R")
            grid.put(x + i * 2 + 1, 30, "R")


def _outline(grid: _Grid, hat: bool) -> None:
    edge = [
        (x, y)
        for y in range(SIZE)
        for x in range(SIZE)
        if grid.get(x, y) == "."
        and any(grid.get(x + dx, y + dy) != "." for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
    ]
    for x, y in edge:
        grid.put(x, y, "K")
    for x in range(SIZE):
        if hat and grid.get(x, 13) == "z" and grid.get(x, 14) in "Hh":
            grid.put(x, 14, "K")
        if grid.get(x, 38) in "st" and grid.get(x, 39) not in ".K":
            grid.put(x, 38, "K")


def sprite(name: str) -> list[str]:
    """The portrait as rows of palette codes, '.' where nothing is drawn."""
    look = looks(name)
    grid = _Grid()
    _body(grid, look.stripes)
    _face(grid)
    _hair(grid, look.hat)
    if look.hat:
        _hard_hat(grid)
    _features(grid)
    _outline(grid, look.hat)
    return ["".join(row) for row in grid.cells]


def palette(name: str) -> dict[str, str]:
    """Each palette code's color for this name."""
    look = looks(name)
    hair, eyes, skin, clothes = (
        HAIRS[look.hair],
        HAIRS[look.eyes],
        SKINS[look.skin],
        CLOTHES[look.clothes],
    )
    return {
        **FIXED,
        "H": hair[0],
        "h": hair[1],
        "j": hair[2],
        "I": eyes[0],
        "i": eyes[1],
        "l": eyes[2],
        "S": skin[0],
        "s": skin[1],
        "t": skin[2],
        "O": clothes[0],
        "o": clothes[1],
        "V": clothes[2],
    }


def _png(rows: list[str], colors: dict[str, str]) -> bytes:
    """A PNG of the rows, see-through where nothing is drawn."""
    rgba = {code: bytes.fromhex(color[1:]) + b"\xff" for code, color in colors.items()}
    rgba["."] = b"\x00\x00\x00\x00"
    raw = b"".join(b"\x00" + b"".join(rgba[c] for c in row) for row in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def png(name: str) -> bytes:
    """The name's avatar as a PNG."""
    return _png(sprite(name), palette(name))


@cache
def data_uri(name: str) -> str:
    """The name's avatar as the page takes it."""
    return "data:image/png;base64," + base64.b64encode(png(name)).decode("ascii")
