"""BLE client for the boards (micro:bit Bluetooth profile).

Deliberately free of Home Assistant imports so it can later move into a
standalone PyPI library (roadmap 6c). Home Assistant patches bleak, so inside
HA the connection automatically runs over whatever adapter or proxy
(e.g. an Echo Show with TECHO5) has the best path to the device.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from .boards import Board, OrientationMap
from .const import (
    ACCELEROMETER_DATA_CHAR,
    ACCELEROMETER_PERIOD_CHAR,
    ACCELEROMETER_PERIOD_MS,
    BUTTON_A_CHAR,
    BUTTON_B_CHAR,
    FIRMWARE_REVISION_CHAR,
    LED_MATRIX_CHAR,
    LED_TEXT_CHAR,
    LONG_PRESS_DEFAULT,
    MODEL_NUMBER_CHAR,
    ORIENTATION_CONFIRM_SAMPLES,
    ORIENTATION_MARGIN_MG,
    ORIENTATION_THRESHOLD_MG,
    SERIAL_NUMBER_CHAR,
    SERVICE_FEATURES,
    TEMPERATURE_DATA_CHAR,
    TEMPERATURE_MIN_CHANGE,
    TEMPERATURE_PERIOD_CHAR,
    TEMPERATURE_PERIOD_MS,
    TEMPERATURE_PUBLISH_EVERY,
    TEMPERATURE_WINDOW,
    ButtonEvent,
    ButtonTarget,
    Feature,
    Orientation,
    Topic,
)

_LOGGER = logging.getLogger(__name__)

type Acceleration = tuple[int, int, int]

_BROADCAST = (Topic.CONNECTION, Topic.OPTIONS)

# Services that notify periodically - only these give the watchdog a pulse.
HEARTBEAT_FEATURES = frozenset({Feature.TEMPERATURE, Feature.ACCELEROMETER})


def parse_temperature(data: bytes | bytearray) -> int:
    """Decode the temperature characteristic (signed int8, °C)."""
    return int.from_bytes(data[:1], "little", signed=True)


def parse_acceleration(data: bytes | bytearray) -> Acceleration:
    """Decode the accelerometer characteristic: x, y, z as int16 milli-g."""
    x, y, z = struct.unpack_from("<hhh", data)
    return x, y, z


def detect_orientation(
    acceleration: Acceleration,
    orientation_map: OrientationMap,
    previous: Orientation | None = None,
) -> Orientation | None:
    """Return which way the board points, keeping `previous` if unclear.

    Unclear means: the strongest axis is below the threshold, or it is not
    clearly ahead of the second-strongest one (board held at an angle).
    """
    first, second = sorted(range(3), key=lambda i: abs(acceleration[i]))[:0:-1]
    value = acceleration[first]
    if abs(value) < ORIENTATION_THRESHOLD_MG:
        return previous
    if abs(value) - abs(acceleration[second]) < ORIENTATION_MARGIN_MG:
        return previous
    return orientation_map[(first, 1 if value > 0 else -1)]


class TemperatureFilter:
    """Turn whole-degree readings into a calm value with one decimal.

    Keeps a sliding window of raw samples, recomputes the mean every
    `publish_every` samples and only takes it over if it moved by at least
    `min_change`. The very first sample is taken over at once, so a value
    shows up right after connecting.
    """

    def __init__(
        self,
        window: int = TEMPERATURE_WINDOW,
        publish_every: int = TEMPERATURE_PUBLISH_EVERY,
        min_change: float = TEMPERATURE_MIN_CHANGE,
    ) -> None:
        """Initialize."""
        self._samples: deque[int] = deque(maxlen=window)
        self._publish_every = publish_every
        self._min_change = min_change
        self._since_publish = 0
        self.value: float | None = None

    def reset(self) -> None:
        """Forget all samples (after a long gap they are stale)."""
        self._samples.clear()
        self._since_publish = 0
        self.value = None

    def add(self, raw: int) -> bool:
        """Add a raw sample; return True if `value` changed."""
        self._samples.append(raw)
        if self.value is None:
            self.value = float(raw)
            self._since_publish = 0
            return True
        self._since_publish += 1
        if self._since_publish < self._publish_every:
            return False
        self._since_publish = 0
        mean = round(sum(self._samples) / len(self._samples), 1)
        if abs(mean - self.value) < self._min_change:
            return False
        self.value = mean
        return True


type ButtonEventTuple = tuple[ButtonTarget, ButtonEvent]


class BoardNotConnectedError(Exception):
    """A write was attempted while there is no connection."""


class ButtonTracker:
    """Turn raw button states into short/long/A+B events.

    Pure logic without timers or I/O: the caller passes the current time
    and calls `poll()` once `long_press_due()` is reached.

    Rules:
    - A gesture starts with the first press and ends when all buttons are up.
    - Both buttons down at the same time make it an A+B gesture; then A and B
      do not fire on their own.
    - `long_press` fires once, while still held, after `threshold` seconds
      (for A+B: counted from the moment both are down).
    - `short_press` fires on release, unless `long_press` already fired.
    - A release without a gesture (button was held while connecting) and
      repeated notifications with the same state are ignored.
    """

    def __init__(self, threshold: float = LONG_PRESS_DEFAULT) -> None:
        """Initialize."""
        self.threshold = threshold
        self._down = {ButtonTarget.A: False, ButtonTarget.B: False}
        self._active = False
        self._combo = False
        self._since = 0.0
        self._long_fired = False

    def reset(self) -> None:
        """Forget everything (connection lost or re-established)."""
        self._down = dict.fromkeys(self._down, False)
        self._active = False
        self._combo = False
        self._long_fired = False

    @property
    def _target(self) -> ButtonTarget:
        if self._combo:
            return ButtonTarget.AB
        return ButtonTarget.A if self._down[ButtonTarget.A] else ButtonTarget.B

    def long_press_due(self) -> float | None:
        """Time at which `poll()` should run, or None if nothing is pending."""
        if not self._active or self._long_fired:
            return None
        return self._since + self.threshold

    def update(
        self, button: ButtonTarget, pressed: bool, now: float
    ) -> ButtonEventTuple | None:
        """Process a new state of button A or B; return an event, if any."""
        if self._down[button] == pressed:
            return None  # repeated value (e.g. firmware "long" = still down)
        if pressed:
            self._down[button] = True
            if not self._active:
                self._active = True
                self._since = now
            elif not self._long_fired and all(self._down.values()):
                self._combo = True
                self._since = now  # A+B long press counts from here
            return None

        target = self._target  # before the release changes it
        self._down[button] = False
        if not self._active or any(self._down.values()):
            return None  # stale release, or one of A+B still held
        fired = self._long_fired
        self._active = self._combo = self._long_fired = False
        return None if fired else (target, ButtonEvent.SHORT_PRESS)

    def poll(self, now: float) -> ButtonEventTuple | None:
        """Fire the long press if it is due and the gesture is still held."""
        due = self.long_press_due()
        if due is None or now < due:
            return None
        if self._combo and not all(self._down.values()):
            return None  # one of A+B already released: no long press
        self._long_fired = True
        return self._target, ButtonEvent.LONG_PRESS


def _decode_text(data: bytes | bytearray) -> str | None:
    text = bytes(data).decode("utf-8", errors="replace").strip("\x00 ").strip()
    return text or None


@dataclass(slots=True)
class BoardInfo:
    """Static device information from the Device Information service."""

    model: str | None = None
    firmware: str | None = None
    serial: str | None = None


type Listener = Callable[[], None]
type ButtonListener = Callable[[ButtonTarget, ButtonEvent], None]


class BoardClient:
    """One board with a persistent BLE connection and notifications."""

    def __init__(self, ble_device: BLEDevice, board: Board) -> None:
        """Initialize."""
        self._ble_device = ble_device
        self.board = board
        self._client: BleakClientWithServiceCache | None = None
        self._connect_lock = asyncio.Lock()
        self._closing = False
        self._listeners: list[tuple[Topic | None, Listener]] = []
        self.info = BoardInfo()
        self.features: set[Feature] = set()
        self.temperature_raw: int | None = None
        self._temperature_filter = TemperatureFilter()
        self.acceleration: Acceleration | None = None
        self.orientation: Orientation | None = None
        self._pending_orientation: Orientation | None = None
        self._pending_count = 0
        self._buttons = ButtonTracker()
        self._button_timer: asyncio.TimerHandle | None = None
        self._button_listeners: list[ButtonListener] = []
        self._clock: Callable[[], float] = time.monotonic  # tests replace it
        # True while the display is upside down: then the left button is "A".
        self.swap_buttons: Callable[[], bool] = lambda: False
        # Last sign of life (connect or any notification)
        self.last_seen: float | None = None  # time.monotonic()
        self.last_seen_utc: datetime | None = None

    # ---- properties -------------------------------------------------------

    @property
    def address(self) -> str:
        """Bluetooth address (static random address on the board)."""
        return self._ble_device.address

    @property
    def name(self) -> str:
        """Advertised name, e.g. "<board> [zogav]"."""
        return self._ble_device.name or self.address

    @property
    def ble_device(self) -> BLEDevice:
        """Current BLEDevice (its details tell which adapter/proxy is used)."""
        return self._ble_device

    @property
    def closing(self) -> bool:
        """True after disconnect() - no more reconnects wanted."""
        return self._closing

    @property
    def is_connected(self) -> bool:
        """Return True while a GATT connection is up."""
        return self._client is not None and self._client.is_connected

    @property
    def temperature(self) -> float | None:
        """Smoothed temperature in °C (one decimal), see TemperatureFilter."""
        return self._temperature_filter.value

    @property
    def has_heartbeat(self) -> bool:
        """True if the program sends periodic notifications (watchdog usable)."""
        return bool(self.features & HEARTBEAT_FEATURES)

    def seconds_since_seen(self) -> float | None:
        """Seconds since the last notification (or connect)."""
        if self.last_seen is None:
            return None
        return time.monotonic() - self.last_seen

    def _mark_alive(self) -> None:
        self.last_seen = time.monotonic()
        self.last_seen_utc = datetime.now(UTC)

    # ---- listeners --------------------------------------------------------

    def set_ble_device(self, ble_device: BLEDevice) -> None:
        """Update the BLEDevice (path/proxy may change between connections)."""
        self._ble_device = ble_device

    def register_callback(
        self, callback: Listener, topic: Topic | None = None
    ) -> Callable[[], None]:
        """Register a callback; returns remover.

        With a topic, the callback only runs for that topic plus connection
        and option changes (those concern everyone). Without one, it runs
        for everything.
        """
        entry = (topic, callback)
        self._listeners.append(entry)

        def _remove() -> None:
            self._listeners.remove(entry)

        return _remove

    @property
    def long_press_threshold(self) -> float:
        """Seconds a button must be held for a long press."""
        return self._buttons.threshold

    @long_press_threshold.setter
    def long_press_threshold(self, seconds: float) -> None:
        self._buttons.threshold = seconds

    def register_button_callback(self, callback: ButtonListener) -> Callable[[], None]:
        """Register a callback for button events; returns remover."""
        self._button_listeners.append(callback)

        def _remove() -> None:
            self._button_listeners.remove(callback)

        return _remove

    def notify_listeners(self, topic: Topic) -> None:
        """Call the listeners interested in `topic`."""
        for listen_topic, callback in list(self._listeners):
            if listen_topic in (None, topic) or topic in _BROADCAST:
                callback()

    # ---- connection -------------------------------------------------------

    async def connect(self, max_attempts: int = 4) -> None:
        """Connect, read static info, subscribe to notifications."""
        async with self._connect_lock:
            if self.is_connected or self._closing:
                return
            _LOGGER.debug("%s: connecting", self.name)
            client = await establish_connection(
                BleakClientWithServiceCache,
                self._ble_device,
                self.name,
                disconnected_callback=self._on_disconnected,
                ble_device_callback=lambda: self._ble_device,
                max_attempts=max_attempts,
            )
            try:
                await self._setup(client)
            except BleakError, TimeoutError:
                await client.disconnect()
                raise
            if self._closing:  # shutdown happened while we were connecting
                await client.disconnect()
                return
            self._client = client
            _LOGGER.debug("%s: connected, features %s", self.name, self.features)
        self.notify_listeners(Topic.CONNECTION)

    async def drop_connection(self) -> None:
        """Tear down a stalled connection; reconnecting stays allowed.

        Used by the watchdog. The disconnect callback normally reports the
        loss; if it does not fire (wrapper quirks), we report it ourselves.
        """
        client = self._client
        if client is None:
            return
        with contextlib.suppress(BleakError, TimeoutError):
            await client.disconnect()
        if self._client is not None:
            self._client = None
            self._reset_buttons()
            self.notify_listeners(Topic.CONNECTION)

    async def disconnect(self) -> None:
        """Disconnect for good (unload / HA shutdown)."""
        self._closing = True
        self._reset_buttons()
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            await client.disconnect()
        self.notify_listeners(Topic.CONNECTION)

    async def _setup(self, client: BleakClientWithServiceCache) -> None:
        services = client.services
        self.features = {
            feature
            for uuid, feature in SERVICE_FEATURES.items()
            if services.get_service(uuid) is not None
        }

        if self.info.model is None:
            self.info = BoardInfo(
                model=await self._read_text(client, MODEL_NUMBER_CHAR),
                firmware=await self._read_text(client, FIRMWARE_REVISION_CHAR),
                serial=await self._read_text(client, SERIAL_NUMBER_CHAR),
            )

        # Samples older than the averaging window are stale: start fresh.
        # After a short drop (e.g. proxy update) the window simply continues.
        gap = self.seconds_since_seen()
        if gap is None or gap > TEMPERATURE_WINDOW * TEMPERATURE_PERIOD_MS / 1000:
            self._temperature_filter.reset()

        if Feature.TEMPERATURE in self.features:
            await self._write_period(
                client, TEMPERATURE_PERIOD_CHAR, TEMPERATURE_PERIOD_MS
            )
            self._add_temperature(
                parse_temperature(await client.read_gatt_char(TEMPERATURE_DATA_CHAR))
            )
            await client.start_notify(TEMPERATURE_DATA_CHAR, self._on_temperature)

        if Feature.ACCELEROMETER in self.features:
            await self._write_period(
                client, ACCELEROMETER_PERIOD_CHAR, ACCELEROMETER_PERIOD_MS
            )
            self._set_acceleration(
                parse_acceleration(
                    await client.read_gatt_char(ACCELEROMETER_DATA_CHAR)
                ),
                confirmed=True,
            )
            await client.start_notify(ACCELEROMETER_DATA_CHAR, self._on_acceleration)

        # Buttons: no initial read. A button held while connecting is ignored
        # until it is released (no gesture is active), so nothing fires.
        self._reset_buttons()
        if Feature.BUTTONS in self.features:
            await client.start_notify(BUTTON_A_CHAR, self._on_button_a)
            await client.start_notify(BUTTON_B_CHAR, self._on_button_b)

        self._mark_alive()

    async def _write_period(
        self, client: BleakClientWithServiceCache, uuid: str, period_ms: int
    ) -> None:
        try:
            await client.write_gatt_char(
                uuid, struct.pack("<H", period_ms), response=True
            )
        except BleakError as err:  # not fatal, device keeps its default
            _LOGGER.debug("%s: could not set period %s: %s", self.name, uuid, err)

    async def _read_text(
        self, client: BleakClientWithServiceCache, uuid: str
    ) -> str | None:
        if client.services.get_characteristic(uuid) is None:
            return None
        try:
            return _decode_text(await client.read_gatt_char(uuid))
        except BleakError as err:
            _LOGGER.debug("%s: could not read %s: %s", self.name, uuid, err)
            return None

    def _add_temperature(self, raw: int) -> bool:
        """Store a raw reading; return True if the smoothed value changed."""
        self.temperature_raw = raw
        return self._temperature_filter.add(raw)

    def _set_acceleration(
        self, acceleration: Acceleration, *, confirmed: bool = False
    ) -> bool:
        """Store acceleration; return True if the orientation changed.

        A new orientation only counts after ORIENTATION_CONFIRM_SAMPLES equal
        readings in a row, unless `confirmed` (first reading after connect).
        """
        self.acceleration = acceleration
        candidate = detect_orientation(
            acceleration, self.board.orientation_map, self.orientation
        )
        if candidate == self.orientation:
            self._pending_orientation = None
            self._pending_count = 0
            return False
        if candidate == self._pending_orientation:
            self._pending_count += 1
        else:
            self._pending_orientation = candidate
            self._pending_count = 1
        if not confirmed and self._pending_count < ORIENTATION_CONFIRM_SAMPLES:
            return False
        self.orientation = candidate
        self._pending_orientation = None
        self._pending_count = 0
        return True

    # ---- display ------------------------------------------------------------

    async def write_matrix(self, rows: bytes) -> None:
        """Show a 5x5 image (5 bytes, see display.py)."""
        await self._write(LED_MATRIX_CHAR, rows)

    async def write_text(self, text: str) -> None:
        """Let the firmware scroll a text (ASCII, at most 20 bytes)."""
        await self._write(LED_TEXT_CHAR, text.encode("ascii", "replace")[:20])

    async def _write(self, char: str, data: bytes) -> None:
        client = self._client
        if client is None or not client.is_connected:
            raise BoardNotConnectedError
        try:
            await client.write_gatt_char(char, data, response=True)
        except BleakError as err:
            raise BoardNotConnectedError from err

    # ---- buttons ------------------------------------------------------------

    def _reset_buttons(self) -> None:
        self._buttons.reset()
        if self._button_timer is not None:
            self._button_timer.cancel()
            self._button_timer = None

    def _button_changed(self, button: ButtonTarget, data: bytes | bytearray) -> None:
        # 0 = up, 1 = down, 2 = firmware "long" (still down for us)
        pressed = len(data) > 0 and data[0] != 0
        if self.swap_buttons():
            button = ButtonTarget.B if button is ButtonTarget.A else ButtonTarget.A
        self._emit_button(self._buttons.update(button, pressed, self._clock()))
        self._schedule_button_poll()

    def _schedule_button_poll(self) -> None:
        if self._button_timer is not None:
            self._button_timer.cancel()
            self._button_timer = None
        if (due := self._buttons.long_press_due()) is None:
            return
        loop = asyncio.get_running_loop()
        delay = max(0.0, due - self._clock())
        self._button_timer = loop.call_later(delay, self._button_poll)

    def _button_poll(self) -> None:
        self._button_timer = None
        self._emit_button(self._buttons.poll(self._clock()))

    def _emit_button(self, event: ButtonEventTuple | None) -> None:
        if event is None:
            return
        target, kind = event
        _LOGGER.debug("%s: %s %s", self.name, target, kind)
        for callback in list(self._button_listeners):
            callback(target, kind)

    # ---- bleak callbacks (run in the event loop) ---------------------------

    def _on_button_a(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._mark_alive()
        self._button_changed(ButtonTarget.A, data)

    def _on_button_b(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._mark_alive()
        self._button_changed(ButtonTarget.B, data)

    def _on_temperature(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._mark_alive()
        if self._add_temperature(parse_temperature(data)):
            self.notify_listeners(Topic.TEMPERATURE)
        self.notify_listeners(Topic.ACTIVITY)

    def _on_acceleration(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._mark_alive()
        self.notify_listeners(Topic.ACTIVITY)
        if self._set_acceleration(parse_acceleration(data)):
            _LOGGER.debug("%s: orientation now %s", self.name, self.orientation)
            self.notify_listeners(Topic.ORIENTATION)
        self.notify_listeners(Topic.ACCELERATION)

    def _on_disconnected(self, _client: BleakClientWithServiceCache) -> None:
        # No identity check against self._client: inside HA the callback may
        # receive a wrapper object instead of our client instance.
        if self._client is None:
            return  # failed attempt inside establish_connection, ignore
        self._client = None
        self._reset_buttons()
        if not self._closing:
            _LOGGER.info(
                "%s: disconnected, waiting for it to advertise again", self.name
            )
        self.notify_listeners(Topic.CONNECTION)
