"""Supported boards.

The only place that names boards: everything else in the integration speaks
of "the board". All boards here use the same Bluetooth profile (services for
temperature, accelerometer, buttons and the 5x5 LED display); they differ in
name, maker and how the accelerometer is mounted.

Keep this module free of Home Assistant imports (see device.py).
"""

from __future__ import annotations

from dataclasses import dataclass

from .const import Orientation

type OrientationMap = dict[tuple[int, int], Orientation]


@dataclass(frozen=True, slots=True)
class Board:
    """One kind of board."""

    key: str  # stored in the config entry
    name_prefix: str  # advertised Bluetooth name, followed by " [abcde]"
    manufacturer: str
    model: str  # fallback if the board does not report a model number
    # (axis index, sign of the gravity reading) -> orientation
    orientation_map: OrientationMap
    orientation_verified: bool  # checked on real hardware
    # Texts written to the LED service scroll on the board itself. If False,
    # the integration renders the scrolling text frame by frame.
    firmware_scroll: bool = True


BOARDS: tuple[Board, ...] = (
    Board(
        key="calliope_mini",
        name_prefix="Calliope mini",
        manufacturer="Calliope gGmbH",
        model="Calliope mini",
        # Checked on hardware (14.12.2026): y > 0 means USB on top.
        orientation_map={
            (2, -1): Orientation.DISPLAY_UP,
            (2, 1): Orientation.DISPLAY_DOWN,
            (1, 1): Orientation.USB_UP,
            (1, -1): Orientation.USB_DOWN,
            (0, -1): Orientation.TILT_LEFT,
            (0, 1): Orientation.TILT_RIGHT,
        },
        orientation_verified=True,
    ),
    Board(
        key="microbit",
        name_prefix="BBC micro:bit",
        manufacturer="Micro:bit Educational Foundation",
        model="BBC micro:bit",
        # Checked on hardware (V2.21, 21.12.2026): y < 0 means USB on top.
        orientation_map={
            (2, -1): Orientation.DISPLAY_UP,
            (2, 1): Orientation.DISPLAY_DOWN,
            (1, -1): Orientation.USB_UP,
            (1, 1): Orientation.USB_DOWN,
            (0, -1): Orientation.TILT_LEFT,
            (0, 1): Orientation.TILT_RIGHT,
        },
        orientation_verified=True,
        # V2.21: a text written to the LED service does not scroll, images work.
        firmware_scroll=False,
    ),
)

BOARDS_BY_KEY: dict[str, Board] = {board.key: board for board in BOARDS}


def board_for_name(name: str | None) -> Board | None:
    """Find the board by its advertised name, e.g. '<prefix> [zogav]'."""
    if not name:
        return None
    for board in BOARDS:
        if name.startswith(board.name_prefix):
            return board
    return None
