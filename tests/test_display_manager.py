"""Tests for the display manager (no Home Assistant involved)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.vitam.const import DisplayOrientation, Orientation
from custom_components.vitam.device import BoardNotConnectedError
from custom_components.vitam.display import (
    BLANK,
    ICONS,
    char_rows,
    glyph_to_rows,
    rotate_180,
    scroll_frames,
)
from custom_components.vitam.display_manager import DisplayManager

HEART = glyph_to_rows(ICONS["heart"])


class FakeDevice:
    """Records display writes."""

    def __init__(self) -> None:
        self.is_connected = True
        self.board = SimpleNamespace(firmware_scroll=True)
        self.orientation: Orientation | None = None
        self.writes: list[tuple[str, object]] = []

    async def write_matrix(self, rows: bytes) -> None:
        if not self.is_connected:
            raise BoardNotConnectedError
        self.writes.append(("matrix", rows))

    async def write_text(self, text: str) -> None:
        if not self.is_connected:
            raise BoardNotConnectedError
        self.writes.append(("text", text))


@pytest.fixture
def device() -> FakeDevice:
    return FakeDevice()


@pytest.fixture
def tasks() -> list[asyncio.Task]:
    return []


@pytest.fixture
def manager(device: FakeDevice, tasks: list[asyncio.Task]) -> DisplayManager:
    def create_task(coro, _name):
        task = asyncio.get_running_loop().create_task(coro)
        tasks.append(task)
        return task

    display = DisplayManager(device, create_task)  # type: ignore[arg-type]
    display.frame_delay = 0
    display.restore_delay = 0
    return display


async def _settle(tasks: list[asyncio.Task]) -> None:
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_text_scrolled_by_firmware(manager, device) -> None:
    """Without rotation the firmware scrolls the text."""
    await manager.show_text("  Hallo Welt ")
    assert device.writes == [("text", "Hallo Welt")]
    assert manager.last_text == "Hallo Welt"


async def test_text_rendered_if_firmware_cannot_scroll(manager, device, tasks) -> None:
    """Boards without firmware scrolling get unrotated frames."""
    device.board.firmware_scroll = False
    await manager.show_text("Hi")
    await _settle(tasks)
    assert device.writes == [("matrix", frame) for frame in scroll_frames("Hi")]
    assert manager.last_text == "Hi"


async def test_single_character_stands_still(manager, device) -> None:
    """One character is drawn as an image instead of scrolling."""
    await manager.show_text("w")
    assert device.writes == [("matrix", char_rows("W"))]


async def test_rotated_text_rendered_by_integration(manager, device, tasks) -> None:
    """Rotated text: frames over the matrix, each turned, ending blank."""
    manager.mode = DisplayOrientation.ROTATED
    await manager.show_text("Hi")
    await _settle(tasks)
    assert all(kind == "matrix" for kind, _ in device.writes)
    assert len(device.writes) > 5
    assert device.writes[-1] == ("matrix", rotate_180(BLANK))


async def test_rotated_image(manager, device) -> None:
    """Images are turned upside down when rotated."""
    manager.mode = DisplayOrientation.ROTATED
    await manager.show_image(HEART)
    assert device.writes == [("matrix", rotate_180(HEART))]


async def test_auto_rotation_follows_orientation(manager, device) -> None:
    """AUTO rotates while the board hangs with USB down."""
    manager.mode = DisplayOrientation.AUTO
    device.orientation = Orientation.USB_UP
    assert not manager.rotated
    device.orientation = Orientation.USB_DOWN
    assert manager.rotated


async def test_duration_clears(manager, device, tasks) -> None:
    """With a duration the display is cleared afterwards."""
    await manager.show_text("W", duration=0.01)
    await _settle(tasks)
    assert device.writes[-1] == ("matrix", BLANK)
    assert manager.last_text is None


async def test_new_command_cancels_scroll(manager, device, tasks) -> None:
    """A new command stops a running scroll."""
    manager.mode = DisplayOrientation.ROTATED
    manager.frame_delay = 10
    await manager.show_text("long text")
    await asyncio.sleep(0)
    await manager.show_image(HEART)
    await _settle(tasks)
    assert tasks[0].cancelled()
    assert device.writes[-1] == ("matrix", rotate_180(HEART))


async def test_text_while_disconnected_raises(manager, device) -> None:
    """Scrolling text cannot wait for a connection."""
    device.is_connected = False
    with pytest.raises(BoardNotConnectedError):
        await manager.show_text("Hallo")


async def test_persistent_image_waits_for_connection(manager, device, tasks) -> None:
    """A standing image sent while disconnected appears after the connect."""
    device.is_connected = False
    await manager.show_text("W")
    assert device.writes == []
    device.is_connected = True
    manager.on_connected()
    await _settle(tasks)
    assert device.writes == [("matrix", char_rows("W"))]


async def test_restore_after_reconnect(manager, device, tasks) -> None:
    """Persistent content comes back after a reconnect; text does not."""
    await manager.show_image(HEART)
    device.writes.clear()
    manager.on_connected()
    await _settle(tasks)
    assert device.writes == [("matrix", HEART)]

    await manager.show_text("Hallo")  # scrolling text is not persistent
    device.writes.clear()
    manager.on_connected()
    await _settle(tasks)
    assert device.writes == []


async def test_rotation_change_redraws(manager, device, tasks) -> None:
    """Turning the board (or the option) redraws persistent content."""
    await manager.show_image(HEART)
    manager.mode = DisplayOrientation.ROTATED
    manager.on_rotation_changed()
    await _settle(tasks)
    assert device.writes[-1] == ("matrix", rotate_180(HEART))


async def test_clear(manager, device) -> None:
    """Clear blanks the display and forgets persistent content."""
    changes = []
    manager.on_change = lambda: changes.append(manager.last_text)
    await manager.show_text("W")
    await manager.clear()
    assert device.writes[-1] == ("matrix", BLANK)
    assert manager.last_text is None
    assert changes == ["W", None]
    device.writes.clear()
    manager.on_connected()
    assert device.writes == []
