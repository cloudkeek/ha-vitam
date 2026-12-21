"""Tests for the HA-independent BLE device layer."""

from __future__ import annotations

import struct

import pytest
from bleak.backends.device import BLEDevice

from custom_components.vitam.boards import BOARDS, board_for_name
from custom_components.vitam.const import ButtonEvent, ButtonTarget, Orientation
from custom_components.vitam.device import (
    BoardClient,
    ButtonTracker,
    TemperatureFilter,
    _decode_text,
    detect_orientation,
    parse_acceleration,
    parse_temperature,
)

from .conftest import BOARD, BOARD_ADDRESS, BOARD_NAME

MAP = BOARD.orientation_map
Ori = Orientation


def test_parse_temperature() -> None:
    """Temperature is a signed int8."""
    assert parse_temperature(b"\x1a") == 26
    assert parse_temperature(b"\xfb") == -5
    assert parse_temperature(bytearray(b"\x00")) == 0


def test_decode_text() -> None:
    """Device-info strings are trimmed, empty ones become None."""
    assert _decode_text(b"Board V2.0\x00") == "Board V2.0"
    assert _decode_text(b"\x00\x00") is None


def test_parse_acceleration() -> None:
    """Accelerometer: three little-endian int16 milli-g values."""
    data = struct.pack("<hhh", 12, -1024, 30)
    assert parse_acceleration(data) == (12, -1024, 30)


@pytest.mark.parametrize(
    ("acceleration", "expected"),
    [
        ((0, 0, -1000), Orientation.DISPLAY_UP),
        ((0, 0, 1000), Orientation.DISPLAY_DOWN),
        ((0, 1000, 0), Orientation.USB_UP),
        ((0, -1000, 0), Orientation.USB_DOWN),
        ((-1000, 0, 0), Orientation.TILT_LEFT),
        ((1000, 0, 0), Orientation.TILT_RIGHT),
    ],
)
def test_detect_orientation(acceleration, expected) -> None:
    """The dominant gravity axis decides the orientation."""
    assert detect_orientation(acceleration, MAP) is expected


def test_detect_orientation_hysteresis() -> None:
    """In-between positions keep the previous orientation."""
    diagonal = (0, 600, -600)  # 45°, no axis above the threshold
    assert detect_orientation(diagonal, MAP, Orientation.USB_UP) is Orientation.USB_UP
    assert detect_orientation(diagonal, MAP) is None


def test_detect_orientation_45_degrees_keeps_previous() -> None:
    """At ~45° two axes read ~707 mg - that must not flip the state.

    This was the flicker seen on 15.12.2026 with the old 700 mg threshold.
    """
    at_45 = (707, 0, -707)
    assert (
        detect_orientation(at_45, MAP, Orientation.DISPLAY_UP) is Orientation.DISPLAY_UP
    )
    assert (
        detect_orientation(at_45, MAP, Orientation.TILT_RIGHT) is Orientation.TILT_RIGHT
    )


def test_detect_orientation_needs_margin() -> None:
    """Above the threshold but not clearly ahead (board shaken) → keep."""
    close_call = (0, 850, -720)  # y leads by only 130 mg
    assert (
        detect_orientation(close_call, MAP, Orientation.DISPLAY_UP)
        is Orientation.DISPLAY_UP
    )
    clear = (0, 900, -300)
    assert detect_orientation(clear, MAP, Orientation.DISPLAY_UP) is Orientation.USB_UP


def _board() -> BoardClient:
    return BoardClient(BLEDevice(BOARD_ADDRESS, BOARD_NAME, None), BOARD)


def test_orientation_debounce() -> None:
    """A new orientation counts only after two equal readings in a row."""
    device = _board()
    flat = (0, 0, -1000)
    right = (1000, 0, 0)

    assert device._set_acceleration(flat, confirmed=True)  # first reading
    assert device.orientation is Orientation.DISPLAY_UP

    # Passing through "tilt right" while turning: one reading is not enough.
    assert not device._set_acceleration(right)
    assert not device._set_acceleration(flat)
    assert device.orientation is Orientation.DISPLAY_UP

    # Really tilted: second reading in a row switches.
    assert not device._set_acceleration(right)
    assert device._set_acceleration(right)
    assert device.orientation is Orientation.TILT_RIGHT


def test_temperature_filter_first_value_immediately() -> None:
    """Right after connecting the raw value shows up at once."""
    temp = TemperatureFilter(window=30, publish_every=6, min_change=0.2)
    assert temp.add(16)
    assert temp.value == 16.0


def test_temperature_filter_calms_flapping() -> None:
    """15/16 flapping (as on 16.12.2026) settles near 15.5 with few updates."""
    temp = TemperatureFilter(window=30, publish_every=6, min_change=0.2)
    temp.add(16)
    changes = sum(temp.add(15 if i % 2 else 16) for i in range(360))  # 1 h
    assert temp.value is not None
    assert 15.3 <= temp.value <= 15.7
    assert changes <= 3  # raw value changed 360 times


def test_temperature_filter_follows_real_change() -> None:
    """A real change of 2 °C shows within 2 min and is complete after 7 min."""
    temp = TemperatureFilter(window=30, publish_every=6, min_change=0.2)
    for _ in range(30):
        temp.add(18)
    for _ in range(12):  # 2 min at 20 °C: first steps visible
        temp.add(20)
    assert temp.value is not None
    assert 18.2 <= temp.value < 20.0
    for _ in range(30):  # 5 more minutes
        temp.add(20)
    assert temp.value == 20.0


def test_temperature_filter_reset() -> None:
    """After a reset the next sample is taken over directly."""
    temp = TemperatureFilter()
    temp.add(18)
    temp.reset()
    assert temp.value is None
    assert temp.add(12)
    assert temp.value == 12.0


# ---- buttons --------------------------------------------------------------

A, B, AB = ButtonTarget.A, ButtonTarget.B, ButtonTarget.AB
SHORT, LONG = ButtonEvent.SHORT_PRESS, ButtonEvent.LONG_PRESS


def test_button_short_press_fires_on_release() -> None:
    """Nothing on press, short press on release."""
    tracker = ButtonTracker(threshold=1.0)
    assert tracker.update(A, True, 0.0) is None
    assert tracker.poll(0.5) is None  # not due yet
    assert tracker.update(A, False, 0.3) == (A, SHORT)
    assert tracker.long_press_due() is None


def test_button_long_press_fires_while_held() -> None:
    """Long press after the threshold, no short press on release."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(B, True, 10.0)
    assert tracker.long_press_due() == 11.0
    assert tracker.poll(11.0) == (B, LONG)
    assert tracker.poll(12.0) is None  # only once
    assert tracker.update(B, False, 12.5) is None


def test_button_threshold_is_adjustable() -> None:
    """The threshold can change at runtime (options flow)."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.threshold = 2.0
    tracker.update(A, True, 0.0)
    assert tracker.poll(1.5) is None
    assert tracker.poll(2.0) == (A, LONG)


def test_buttons_ab_short_press() -> None:
    """Both down together: only A+B fires, not A or B."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    tracker.update(B, True, 0.1)
    assert tracker.update(A, False, 0.3) is None
    assert tracker.update(B, False, 0.4) == (AB, SHORT)


def test_buttons_ab_long_press_counts_from_second_button() -> None:
    """The A+B long press starts when both are down."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    tracker.update(B, True, 0.5)
    assert tracker.poll(1.0) is None  # A alone would be due, A+B is not
    assert tracker.poll(1.5) == (AB, LONG)
    assert tracker.update(B, False, 2.0) is None
    assert tracker.update(A, False, 2.1) is None


def test_buttons_ab_no_long_press_after_partial_release() -> None:
    """One of A+B released before the threshold: short A+B, no long."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    tracker.update(B, True, 0.1)
    tracker.update(B, False, 0.5)
    assert tracker.poll(1.1) is None
    assert tracker.update(A, False, 1.5) == (AB, SHORT)


def test_button_second_press_after_long_is_no_combo() -> None:
    """A held long, then B: the gesture is already decided."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    assert tracker.poll(1.0) == (A, LONG)
    tracker.update(B, True, 1.2)
    assert tracker.update(B, False, 1.3) is None
    assert tracker.update(A, False, 1.4) is None
    # next gesture starts clean
    tracker.update(B, True, 2.0)
    assert tracker.update(B, False, 2.1) == (B, SHORT)


def test_button_held_while_connecting_is_ignored() -> None:
    """A release without a press seen (held during connect) fires nothing."""
    tracker = ButtonTracker()
    assert tracker.update(A, False, 0.0) is None
    assert tracker.long_press_due() is None


def test_button_repeated_values_are_ignored() -> None:
    """Firmware 'long' (2) arrives as another 'down': no effect."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    assert tracker.update(A, True, 0.2) is None
    assert tracker.long_press_due() == 1.0  # not restarted
    assert tracker.update(A, False, 0.4) == (A, SHORT)


def test_button_reset_drops_pending_gesture() -> None:
    """After a connection loss a pending press must not fire later."""
    tracker = ButtonTracker(threshold=1.0)
    tracker.update(A, True, 0.0)
    tracker.reset()
    assert tracker.poll(2.0) is None
    assert tracker.update(A, False, 2.1) is None


def test_board_for_name() -> None:
    """Every board is found by its advertised name; others are not."""
    for board in BOARDS:
        assert board_for_name(f"{board.name_prefix} [abcde]") is board
    assert board_for_name("Some headphones") is None
    assert board_for_name(None) is None


def test_orientation_maps_are_complete() -> None:
    """Each board maps all six axis directions to six distinct orientations."""
    keys = {(axis, sign) for axis in range(3) for sign in (-1, 1)}
    for board in BOARDS:
        assert set(board.orientation_map) == keys
        assert len(set(board.orientation_map.values())) == 6


@pytest.mark.parametrize("board", BOARDS, ids=lambda board: board.key)
def test_usb_up_is_positive_y(board) -> None:
    """All boards so far read y > 0 with USB on top (checked on hardware)."""
    assert detect_orientation((0, 1000, 0), board.orientation_map) is Orientation.USB_UP
    assert (
        detect_orientation((0, -1000, 0), board.orientation_map) is Orientation.USB_DOWN
    )
