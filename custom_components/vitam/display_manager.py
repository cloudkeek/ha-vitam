"""What the 5x5 display shows, and for how long.

Home Assistant-free like device.py. One thing is shown at a time: every new
command cancels a running scroll or a pending "clear after duration".

- Text with several characters scrolls once. Without rotation the firmware
  scrolls it; rotated, this class renders it frame by frame. Afterwards the
  text is forgotten, so that the same text can be entered again.
- A single character, an icon or a pattern stands still. Without a duration
  it is *persistent*: it survives reconnects and follows the rotation.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from .const import (
    DISPLAY_RESTORE_DELAY,
    DISPLAY_TEXT_MAX,
    FIRMWARE_CHAR_TIME,
    SCROLL_FRAME_DELAY,
    DisplayOrientation,
    Orientation,
)
from .device import BoardClient, BoardNotConnectedError
from .display import BLANK, char_rows, firmware_text, rotate_180, scroll_frames

_LOGGER = logging.getLogger(__name__)

type TaskFactory = Callable[[Coroutine[Any, Any, None], str], asyncio.Task[None]]


class DisplayManager:
    """Drive the display of one board."""

    def __init__(self, device: BoardClient, create_task: TaskFactory) -> None:
        """Initialize. `create_task` lets HA track (and cancel) the tasks."""
        self._device = device
        self._create_task = create_task
        self.mode = DisplayOrientation.NORMAL
        self.frame_delay = SCROLL_FRAME_DELAY
        self.firmware_char_time = FIRMWARE_CHAR_TIME
        self.restore_delay = DISPLAY_RESTORE_DELAY
        self.last_text: str | None = None  # text on the display, if any
        self.on_change: Callable[[], None] = lambda: None  # last_text changed
        self._persistent: bytes | None = None  # unrotated image to keep
        self._task: asyncio.Task[None] | None = None

    @property
    def rotated(self) -> bool:
        """True if images must be turned upside down."""
        if self.mode is DisplayOrientation.ROTATED:
            return True
        return (
            self.mode is DisplayOrientation.AUTO
            and self._device.orientation is Orientation.USB_DOWN
        )

    # ---- commands -----------------------------------------------------------

    async def show_text(self, text: str, duration: float | None = None) -> None:
        """Scroll a text once; a single character stands still instead."""
        text = text.strip()[:DISPLAY_TEXT_MAX]
        if not text:
            await self.clear()
            return
        if len(text) == 1:
            await self.show_image(char_rows(text), duration, text=text)
            return
        self._set_text(text)
        self._cancel()
        self._persistent = None
        self._require_connection()
        if self.rotated:
            self._task = self._create_task(self._scroll(text), "vitam scroll")
        else:
            await self._device.write_text(firmware_text(text))
            self._task = self._create_task(
                self._forget_after((len(text) + 1) * self.firmware_char_time),
                "vitam firmware scroll",
            )

    async def show_image(
        self, rows: bytes, duration: float | None = None, text: str | None = None
    ) -> None:
        """Show a standing image; persistent unless a duration is given."""
        self._set_text(text)
        self._cancel()
        if duration is None:
            self._persistent = rows
            if not self._device.is_connected:
                return  # shown after the next connect
        else:
            self._persistent = None
            self._require_connection()
        await self._write(rows)
        if duration is not None:
            self._task = self._create_task(
                self._clear_after(duration), "vitam display timeout"
            )

    async def clear(self) -> None:
        """Clear the display and forget persistent content."""
        self._cancel()
        self._persistent = None
        self._set_text(None)
        if self._device.is_connected:
            await self._device.write_matrix(BLANK)

    # ---- events from the coordinator ----------------------------------------

    def on_connected(self) -> None:
        """Restore persistent content once the base program is ready."""
        if self._persistent is None:
            return
        self._cancel()
        self._task = self._create_task(self._restore(), "vitam display restore")

    def on_rotation_changed(self) -> None:
        """Redraw persistent content (option changed or board turned)."""
        if self._persistent is None or not self._device.is_connected:
            return
        self._cancel()
        self._task = self._create_task(self._redraw(), "vitam display redraw")

    def shutdown(self) -> None:
        """Stop running tasks (unload)."""
        self._cancel()

    # ---- internals ------------------------------------------------------------

    def _set_text(self, text: str | None) -> None:
        if text != self.last_text:
            self.last_text = text
            self.on_change()

    def _require_connection(self) -> None:
        if not self._device.is_connected:
            raise BoardNotConnectedError

    def _cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None

    async def _write(self, rows: bytes) -> None:
        await self._device.write_matrix(rotate_180(rows) if self.rotated else rows)

    async def _scroll(self, text: str) -> None:
        with contextlib.suppress(BoardNotConnectedError):
            for frame in scroll_frames(text):
                await self._device.write_matrix(rotate_180(frame))
                await asyncio.sleep(self.frame_delay)
        self._set_text(None)

    async def _forget_after(self, delay: float) -> None:
        await asyncio.sleep(delay)
        self._set_text(None)

    async def _clear_after(self, duration: float) -> None:
        await asyncio.sleep(duration)
        self._set_text(None)
        with contextlib.suppress(BoardNotConnectedError):
            await self._device.write_matrix(BLANK)

    async def _restore(self) -> None:
        await asyncio.sleep(self.restore_delay)
        await self._redraw()

    async def _redraw(self) -> None:
        if self._persistent is None:
            return
        try:
            await self._write(self._persistent)
        except BoardNotConnectedError:
            _LOGGER.debug("Display not restored: connection lost again")
