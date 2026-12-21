"""Tests for the 5x5 font, icons, patterns, rotation and scroll frames."""

from __future__ import annotations

import string

import pytest

from custom_components.vitam.display import (
    BLANK,
    FONT,
    ICONS,
    InvalidPatternError,
    char_rows,
    firmware_text,
    glyph_to_rows,
    parse_pattern,
    rotate_180,
    scroll_frames,
)


def test_glyphs_are_5x5() -> None:
    """Every glyph and icon has 5 rows of 5 cells."""
    for glyph in [*FONT.values(), *ICONS.values()]:
        assert len(glyph) == 5
        assert all(len(row) == 5 and set(row) <= {"#", "."} for row in glyph)


def test_glyph_to_rows_bit_order() -> None:
    """Bit 4 is the leftmost LED, row 0 the top row."""
    rows = glyph_to_rows(("#....", "....#", ".....", ".....", "#####"))
    assert rows == bytes([0b10000, 0b00001, 0, 0, 0b11111])


def test_rotate_180() -> None:
    """Rows reversed and mirrored; twice gives the original."""
    rows = bytes([0b10000, 0b01000, 0, 0, 0b00011])
    assert rotate_180(rows) == bytes([0b11000, 0, 0, 0b00010, 0b00001])
    for icon in ICONS.values():
        assert rotate_180(rotate_180(glyph_to_rows(icon))) == glyph_to_rows(icon)


def test_char_rows_normalizes() -> None:
    """Umlauts without dots, unknown as '?'."""
    assert char_rows("W") == glyph_to_rows(FONT["W"])
    assert char_rows("ä") == char_rows("a")
    assert char_rows("Ä") == char_rows("A")
    assert char_rows("€") == char_rows("?")
    assert char_rows(" ") == BLANK


def test_all_letters_have_their_own_glyph() -> None:
    """Upper and lower case letters and digits are all distinct."""
    chars = string.ascii_letters + string.digits
    assert len({char_rows(char) for char in chars}) == len(chars)


def test_parse_pattern() -> None:
    """25 cells, whitespace ignored, '#'/'1' on and '.'/'0' off."""
    heart = glyph_to_rows(ICONS["heart"])
    assert parse_pattern(".#.#. ##### ##### .###. ..#..") == heart
    assert parse_pattern("01010\n11111\n11111\n01110\n00100") == heart


@pytest.mark.parametrize("pattern", ["", "#" * 24, "#" * 26, "x" * 25])
def test_parse_pattern_invalid(pattern: str) -> None:
    """Wrong length or characters are rejected."""
    with pytest.raises(InvalidPatternError):
        parse_pattern(pattern)


def test_scroll_frames() -> None:
    """Text enters from the right and the last frame is blank."""
    frames = list(scroll_frames("I"))
    # "I" is 3 columns wide: 5 blank + 3 + 1 gap + 5 blank = 14 columns
    assert len(frames) == 14 - 5
    # first frame: the first text column appears on the right edge
    assert frames[0] == bytes([0b00001, 0, 0, 0, 0b00001])
    assert frames[-1] == BLANK
    assert glyph_to_rows(FONT["I"]) in frames


def test_firmware_text() -> None:
    """ASCII only, umlauts replaced, at most 20 characters."""
    assert firmware_text("Wäsche 25°C") == "Wasche 25?C"
    assert len(firmware_text("x" * 30)) == 20
