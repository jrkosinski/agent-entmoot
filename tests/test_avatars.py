"""Avatars: a pixel portrait for each seat, drawn from its name."""

from __future__ import annotations

import base64
import struct
import zlib

from council_of_the_wise import avatars


def _pixels(png: bytes) -> tuple[int, int, bytes]:
    """Width, height and the raw RGBA rows (each led by its filter byte) of a PNG made here."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    at, chunks = 8, {}
    while at < len(png):
        (length,) = struct.unpack(">I", png[at : at + 4])
        kind, data = png[at + 4 : at + 8], png[at + 8 : at + 8 + length]
        (crc,) = struct.unpack(">I", png[at + 8 + length : at + 12 + length])
        assert crc == zlib.crc32(kind + data)
        chunks[kind] = data
        at += 12 + length
    width, height, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    assert (depth, color) == (8, 6)  # 8-bit RGBA
    return width, height, zlib.decompress(chunks[b"IDAT"])


def test_a_name_always_gets_the_same_avatar() -> None:
    assert avatars.png("builder") == avatars.png("builder")
    assert avatars.looks("builder") == avatars.looks("builder")


def test_the_look_comes_from_a_fixed_hash() -> None:
    # Python's own hash() changes between runs; a seat's face must not.
    assert avatars.looks("builder") == avatars.Looks(
        hair=6, eyes=2, skin=3, clothes=3, hat=True, stripes=True
    )


def test_different_names_mostly_look_different() -> None:
    names = ["builder", "skeptic", "visionary", "planner", "keeper", "guest", "bard", "greeter"]
    assert len({avatars.png(n) for n in names}) == len(names)
    assert len({avatars.looks(n).hair for n in names}) > 2
    assert {avatars.looks(n).hat for n in names} == {True, False}


def test_the_avatar_is_a_square_png_with_a_clear_background() -> None:
    width, height, raw = _pixels(avatars.png("skeptic"))
    assert (width, height) == (avatars.SIZE, avatars.SIZE)
    stride = 1 + width * 4
    assert len(raw) == height * stride
    corner_alpha = raw[1 + 3]  # the first pixel's alpha, after the first row's filter byte
    assert corner_alpha == 0
    middle = raw[(height // 2) * stride + 1 + (width // 2) * 4 + 3]
    assert middle == 255


def test_every_code_drawn_has_a_color() -> None:
    for name in ("builder", "visionary", "", "Zoë", "名前"):
        colors = avatars.palette(name)
        rows = avatars.sprite(name)
        assert len(rows) == avatars.SIZE
        assert all(len(row) == avatars.SIZE for row in rows)
        assert {c for row in rows for c in row} - {"."} <= set(colors)


def test_a_hat_or_none_changes_the_drawing() -> None:
    hatted = next(n for n in (f"seat{i}" for i in range(50)) if avatars.looks(n).hat)
    bare = next(n for n in (f"seat{i}" for i in range(50)) if not avatars.looks(n).hat)
    assert "Y" in "".join(avatars.sprite(hatted))
    assert "Y" not in "".join(avatars.sprite(bare))


def test_the_page_gets_a_data_uri_of_the_png() -> None:
    uri = avatars.data_uri("builder")
    prefix = "data:image/png;base64,"
    assert uri.startswith(prefix)
    assert base64.b64decode(uri[len(prefix) :]) == avatars.png("builder")
    assert len(uri) < 2000  # sent with every load: kept small
