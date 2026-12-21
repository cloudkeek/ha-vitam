"""5x5 display: font, icons, patterns, rotation and scroll frames.

Pure functions without Home Assistant or Bluetooth, so they can move into a
separate library later (see device.py).

A display image is 5 bytes, one per row from top to bottom. In each byte,
bit 4 is the leftmost LED and bit 0 the rightmost - the format of the LED
matrix characteristic of the micro:bit Bluetooth profile.
"""

from __future__ import annotations

from collections.abc import Iterator

SIZE = 5
BLANK = bytes(SIZE)

type Glyph = tuple[str, str, str, str, str]


def _g(*rows: str) -> Glyph:
    assert len(rows) == SIZE and all(len(r) == SIZE for r in rows)
    return rows  # type: ignore[return-value]


# Letters, digits and common punctuation; unknown characters are shown as "?".
FONT: dict[str, Glyph] = {
    "A": _g(".###.", "#...#", "#####", "#...#", "#...#"),
    "B": _g("####.", "#...#", "####.", "#...#", "####."),
    "C": _g(".####", "#....", "#....", "#....", ".####"),
    "D": _g("####.", "#...#", "#...#", "#...#", "####."),
    "E": _g("#####", "#....", "####.", "#....", "#####"),
    "F": _g("#####", "#....", "####.", "#....", "#...."),
    "G": _g(".####", "#....", "#..##", "#...#", ".###."),
    "H": _g("#...#", "#...#", "#####", "#...#", "#...#"),
    "I": _g(".###.", "..#..", "..#..", "..#..", ".###."),
    "J": _g("..###", "...#.", "...#.", "#..#.", ".##.."),
    "K": _g("#...#", "#..#.", "###..", "#..#.", "#...#"),
    "L": _g("#....", "#....", "#....", "#....", "#####"),
    "M": _g("#...#", "##.##", "#.#.#", "#...#", "#...#"),
    "N": _g("#...#", "##..#", "#.#.#", "#..##", "#...#"),
    "O": _g(".###.", "#...#", "#...#", "#...#", ".###."),
    "P": _g("####.", "#...#", "####.", "#....", "#...."),
    "Q": _g(".###.", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": _g("####.", "#...#", "####.", "#..#.", "#...#"),
    "S": _g(".####", "#....", ".###.", "....#", "####."),
    "T": _g("#####", "..#..", "..#..", "..#..", "..#.."),
    "U": _g("#...#", "#...#", "#...#", "#...#", ".###."),
    "V": _g("#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": _g("#...#", "#...#", "#.#.#", "##.##", "#...#"),
    "X": _g("#...#", ".#.#.", "..#..", ".#.#.", "#...#"),
    "Y": _g("#...#", ".#.#.", "..#..", "..#..", "..#.."),
    "Z": _g("#####", "...#.", "..#..", ".#...", "#####"),
    "a": _g(".....", ".###.", "#..#.", "#..#.", ".####"),
    "b": _g("#....", "###..", "#..#.", "#..#.", "###.."),
    "c": _g(".....", ".###.", "#....", "#....", ".###."),
    "d": _g("...#.", ".###.", "#..#.", "#..#.", ".###."),
    "e": _g(".##..", "#..#.", "####.", "#....", ".###."),
    "f": _g("..##.", ".#...", "###..", ".#...", ".#..."),
    "g": _g(".###.", "#..#.", ".###.", "...#.", "###.."),
    "h": _g("#....", "###..", "#..#.", "#..#.", "#..#."),
    "i": _g("..#..", ".....", "..#..", "..#..", "..#.."),
    "j": _g("...#.", ".....", "...#.", "...#.", ".##.."),
    "k": _g("#....", "#.#..", "##...", "#.#..", "#..#."),
    "l": _g(".#...", ".#...", ".#...", ".#...", "..##."),
    "m": _g(".....", "##.#.", "#.#.#", "#.#.#", "#...#"),
    "n": _g(".....", "###..", "#..#.", "#..#.", "#..#."),
    "o": _g(".....", ".##..", "#..#.", "#..#.", ".##.."),
    "p": _g(".....", "###..", "#..#.", "###..", "#...."),
    "q": _g(".....", ".###.", "#..#.", ".###.", "...#."),
    "r": _g(".....", "#.##.", "##...", "#....", "#...."),
    "s": _g(".....", ".###.", "##...", "..##.", "###.."),
    "t": _g(".#...", "###..", ".#...", ".#...", "..##."),
    "u": _g(".....", "#..#.", "#..#.", "#..#.", ".###."),
    "v": _g(".....", "#...#", "#...#", ".#.#.", "..#.."),
    "w": _g(".....", "#...#", "#.#.#", "#.#.#", ".#.#."),
    "x": _g(".....", "#..#.", ".##..", ".##..", "#..#."),
    "y": _g(".....", "#..#.", ".###.", "...#.", ".##.."),
    "z": _g(".....", "####.", "..#..", ".#...", "####."),
    "0": _g(".###.", "#..##", "#.#.#", "##..#", ".###."),
    "1": _g("..#..", ".##..", "..#..", "..#..", ".###."),
    "2": _g(".###.", "#...#", "..##.", ".#...", "#####"),
    "3": _g("####.", "....#", ".###.", "....#", "####."),
    "4": _g("...#.", "..##.", ".#.#.", "#####", "...#."),
    "5": _g("#####", "#....", "####.", "....#", "####."),
    "6": _g(".###.", "#....", "####.", "#...#", ".###."),
    "7": _g("#####", "...#.", "..#..", ".#...", ".#..."),
    "8": _g(".###.", "#...#", ".###.", "#...#", ".###."),
    "9": _g(".###.", "#...#", ".####", "....#", ".###."),
    "!": _g("..#..", "..#..", "..#..", ".....", "..#.."),
    "?": _g(".###.", "#...#", "..##.", ".....", "..#.."),
    ".": _g(".....", ".....", ".....", ".....", "..#.."),
    ",": _g(".....", ".....", ".....", "..#..", ".#..."),
    ":": _g(".....", "..#..", ".....", "..#..", "....."),
    "-": _g(".....", ".....", ".###.", ".....", "....."),
    "+": _g(".....", "..#..", ".###.", "..#..", "....."),
    "=": _g(".....", ".###.", ".....", ".###.", "....."),
    "/": _g("....#", "...#.", "..#..", ".#...", "#...."),
    "'": _g("..#..", "..#..", ".....", ".....", "....."),
    "(": _g("...#.", "..#..", "..#..", "..#..", "...#."),
    ")": _g(".#...", "..#..", "..#..", "..#..", ".#..."),
    "%": _g("##..#", "##.#.", "..#..", ".#.##", "#..##"),
    "°": _g(".#...", "#.#..", ".#...", ".....", "....."),
}

# Characters the font lacks but can stand in for.
_SUBSTITUTE = {
    "Ä": "A",
    "Ö": "O",
    "Ü": "U",
    "ä": "a",
    "ö": "o",
    "ü": "u",
    "ß": "s",
    '"': "'",
}

SPACE_WIDTH = 3  # columns for " " while scrolling

ICONS: dict[str, Glyph] = {
    "heart": _g(".#.#.", "#####", "#####", ".###.", "..#.."),
    "small_heart": _g(".....", ".#.#.", ".###.", "..#..", "....."),
    "yes": _g(".....", "....#", "...#.", "#.#..", ".#..."),
    "no": _g("#...#", ".#.#.", "..#..", ".#.#.", "#...#"),
    "happy": _g(".....", ".#.#.", ".....", "#...#", ".###."),
    "sad": _g(".....", ".#.#.", ".....", ".###.", "#...#"),
    "arrow_up": _g("..#..", ".###.", "#.#.#", "..#..", "..#.."),
    "arrow_down": _g("..#..", "..#..", "#.#.#", ".###.", "..#.."),
    "arrow_left": _g("..#..", ".#...", "#####", ".#...", "..#.."),
    "arrow_right": _g("..#..", "...#.", "#####", "...#.", "..#.."),
    "bell": _g("..#..", ".###.", ".###.", "#####", "..#.."),
    "house": _g("..#..", ".###.", "#####", ".#.#.", ".#.#."),
    "music": _g("..##.", "..#.#", "..#..", "###..", "###.."),
    "square": _g("#####", "#...#", "#...#", "#...#", "#####"),
    "diamond": _g("..#..", ".#.#.", "#...#", ".#.#.", "..#.."),
    "exclamation": FONT["!"],
}


class InvalidPatternError(ValueError):
    """A pattern is not 25 LEDs of '#'/'1' (on) and '.'/'0' (off)."""


def glyph_to_rows(glyph: Glyph) -> bytes:
    """Convert a glyph to the 5-byte display format."""
    return bytes(
        sum(1 << (SIZE - 1 - x) for x, c in enumerate(row) if c == "#") for row in glyph
    )


def parse_pattern(pattern: str) -> bytes:
    """Parse 25 LEDs, row by row, e.g. '.#.#. ##### ##### .###. ..#..'."""
    cells = [c for c in pattern if not c.isspace()]
    if len(cells) != SIZE * SIZE or any(c not in "#1.0" for c in cells):
        raise InvalidPatternError(pattern)
    rows = [
        "".join("#" if c in "#1" else "." for c in cells[i : i + SIZE])
        for i in range(0, SIZE * SIZE, SIZE)
    ]
    return glyph_to_rows(tuple(rows))  # type: ignore[arg-type]


def rotate_180(rows: bytes) -> bytes:
    """Turn an image upside down (rows reversed, each row mirrored)."""
    return bytes(int(f"{row:05b}"[::-1], 2) for row in reversed(rows))


def normalize_char(char: str) -> str:
    """Map a character onto the font (substitutes, '?')."""
    char = _SUBSTITUTE.get(char, char)
    if char == " " or char in FONT:
        return char
    return "?"


def char_rows(char: str) -> bytes:
    """A single character as a standing image."""
    char = normalize_char(char)
    return BLANK if char == " " else glyph_to_rows(FONT[char])


def _columns(glyph: Glyph) -> list[int]:
    """Columns of a glyph as 5-bit values (bit 4 = top row), trimmed."""
    cols = [
        sum(1 << (SIZE - 1 - y) for y in range(SIZE) if glyph[y][x] == "#")
        for x in range(SIZE)
    ]
    while cols and cols[0] == 0:
        cols.pop(0)
    while cols and cols[-1] == 0:
        cols.pop()
    return cols


def scroll_frames(text: str) -> Iterator[bytes]:
    """Frames that scroll `text` from right to left, ending blank."""
    strip: list[int] = [0] * SIZE
    for char in text:
        char = normalize_char(char)
        if char == " ":
            strip += [0] * SPACE_WIDTH
        else:
            strip += [*_columns(FONT[char]), 0]
    strip += [0] * SIZE
    for start in range(1, len(strip) - SIZE + 1):
        window = strip[start : start + SIZE]
        yield bytes(
            sum(
                1 << (SIZE - 1 - x)
                for x in range(SIZE)
                if window[x] & (1 << (SIZE - 1 - y))
            )
            for y in range(SIZE)
        )


def firmware_text(text: str) -> str:
    """Text for the firmware's own scrolling (ASCII, at most 20 bytes)."""
    chars = []
    for char in text:
        char = _SUBSTITUTE.get(char, char)
        chars.append(char if 32 <= ord(char) < 127 else "?")
    return "".join(chars)[:20]
