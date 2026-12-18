"""Connection handling: keep one board connected.

Lesson from the first test (14.12.2026): HA's Bluetooth manager only calls
advertisement callbacks when the advertisement *changes*. The board sends
the very same advertisement before and after a reset, so after a disconnect
the callback never fired again. Advertisements alone are therefore not a
reliable reconnect trigger.

Now: after an unexpected disconnect a reconnect loop starts and tries with
increasing pauses (2 s ... 60 s) until the connection is back. Advertisement
callbacks remain as a fast path: when one does arrive (e.g. the device shows
up at another proxy), it wakes the loop immediately.

Watchdog (17.12.2026): HA only records state *changes*, so a connection
that is formally up but silently delivers nothing would look like a
constant value in the history. If a program with periodic services
(temperature, accelerometer) stays silent for WATCHDOG_TIMEOUT, the
connection is torn down and the normal reconnect loop takes over.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from datetime import datetime, timedelta

from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_last_service_info,
    async_register_callback,
    async_scanner_by_source,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    DOMAIN,
    RECONNECT_DELAYS,
    WATCHDOG_CHECK_INTERVAL,
    WATCHDOG_TIMEOUT,
    DisplayOrientation,
    Topic,
)
from .device import BoardClient
from .display_manager import DisplayManager

_LOGGER = logging.getLogger(__name__)

# HA names scanners "<adapter> (<address>)", e.g. "Kitchen Show (AA:BB:...)".
_MAC = r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}"
_TRAILING_ADDRESS = re.compile(rf"\s*\({_MAC}\)\s*$")
_ONLY_ADDRESS = re.compile(rf"^{_MAC}$")


def proxy_display_name(scanner_name: str | None) -> str | None:
    """Scanner name without its Bluetooth address (state goes to logbooks).

    Returns None if nothing but an address is left.
    """
    if not scanner_name:
        return None
    name = _TRAILING_ADDRESS.sub("", scanner_name).strip()
    if not name or _ONLY_ADDRESS.match(name):
        return None
    return name


class VitamCoordinator:
    """Keeps one board connected for one config entry."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, device: BoardClient
    ) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.device = device
        self._reconnect_task: asyncio.Task[None] | None = None
        self._drop_task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._was_connected = False
        # Diagnostics, recorded on every (re)connect.
        # connected_via: proxy/adapter name without address (entity state);
        # connected_via_source: its address (attribute + redacted diagnostics).
        self.connected_via: str | None = None
        self.connected_via_source: str | None = None
        self.rssi_at_connect: int | None = None
        self.reconnect_count = 0
        self.stall_count = 0
        # Display: tasks run as entry background tasks (cancelled on unload).
        self.display = DisplayManager(
            device,
            lambda coro, name: entry.async_create_background_task(hass, coro, name),
        )
        self.display.on_change = lambda: device.notify_listeners(Topic.DISPLAY)
        device.swap_buttons = lambda: self.display.rotated
        self._display_connected = device.is_connected
        self._display_rotated = self.display.rotated

    @property
    def available(self) -> bool:
        """Entities are available while the GATT connection is up."""
        return self.device.is_connected

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start watching the connection; returns a combined unsubscribe."""
        remove_listener = self.device.register_callback(
            self._async_device_changed, Topic.CONNECTION
        )
        remove_display = self.device.register_callback(
            self._async_display_watch, Topic.ORIENTATION
        )
        if self.device.is_connected:
            self._was_connected = True
            self._async_record_path()
        remove_adv = async_register_callback(
            self.hass,
            self._async_handle_advertisement,
            BluetoothCallbackMatcher(address=self.device.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        remove_watchdog = async_track_time_interval(
            self.hass,
            self._async_check_alive,
            timedelta(seconds=WATCHDOG_CHECK_INTERVAL),
            name=f"{DOMAIN} watchdog {self.device.address}",
            cancel_on_shutdown=True,
        )

        @callback
        def _stop() -> None:
            remove_listener()
            remove_display()
            remove_adv()
            remove_watchdog()
            self.display.shutdown()

        return _stop

    @callback
    def async_set_display_mode(self, mode: DisplayOrientation) -> None:
        """Apply the display orientation option (redraws if it changes)."""
        self.display.mode = mode
        self._async_display_watch()

    @callback
    def _async_display_watch(self) -> None:
        """Restore the display after a connect, redraw when rotation flips."""
        connected = self.device.is_connected
        just_connected = connected and not self._display_connected
        self._display_connected = connected
        rotated = self.display.rotated
        rotation_changed = rotated != self._display_rotated
        self._display_rotated = rotated
        if just_connected:
            self.display.on_connected()  # draws with the current rotation
        elif connected and rotation_changed:
            self.display.on_rotation_changed()

    @callback
    def _async_record_path(self) -> None:
        """Remember which adapter/proxy carries the connection, and its RSSI."""
        source: str | None = None
        details = self.device.ble_device.details
        if isinstance(details, dict):
            source = details.get("source")
        last = async_last_service_info(self.hass, self.device.address, connectable=True)
        if last is not None:
            self.rssi_at_connect = last.rssi
            source = source or last.source
        self.connected_via_source = source
        if source is None:
            self.connected_via = None
            return
        scanner = async_scanner_by_source(self.hass, source)
        self.connected_via = proxy_display_name(
            scanner.name if scanner is not None else None
        )

    @callback
    def _async_device_changed(self) -> None:
        """Track connection changes; start the reconnect loop when lost."""
        if self.device.is_connected:
            if not self._was_connected:
                self._was_connected = True
                self._async_record_path()
            return
        self._was_connected = False
        if self.device.closing:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self.entry.async_create_background_task(
            self.hass,
            self._async_reconnect_loop(),
            f"{DOMAIN} reconnect {self.device.address}",
        )

    @callback
    def _async_check_alive(self, _now: datetime | None = None) -> None:
        """Drop a connection that is up but has gone silent."""
        device = self.device
        if not device.is_connected or device.closing or not device.has_heartbeat:
            return
        silent = device.seconds_since_seen()
        if silent is None or silent < WATCHDOG_TIMEOUT:
            return
        if self._drop_task is not None and not self._drop_task.done():
            return
        self.stall_count += 1
        _LOGGER.warning(
            "%s: no data for %.0f s although connected, reconnecting",
            device.name,
            silent,
        )
        self._drop_task = self.entry.async_create_background_task(
            self.hass,
            device.drop_connection(),
            f"{DOMAIN} drop stalled {device.address}",
        )

    @callback
    def _async_handle_advertisement(
        self, service_info: BluetoothServiceInfoBleak, _change: BluetoothChange
    ) -> None:
        self.device.set_ble_device(service_info.device)
        if not self.device.is_connected:
            _LOGGER.debug(
                "%s advertises via %s (RSSI %s), waking reconnect",
                self.device.name,
                service_info.source,
                service_info.rssi,
            )
            self._wake.set()
            self._async_device_changed()

    async def _async_reconnect_loop(self) -> None:
        attempt = 0
        while not self.device.is_connected and not self.device.closing:
            delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            attempt += 1
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), delay)
            if self.device.is_connected or self.device.closing:
                break

            ble_device = async_ble_device_from_address(
                self.hass, self.device.address, connectable=True
            )
            if ble_device is None:
                _LOGGER.debug(
                    "%s: not visible to any adapter/proxy (attempt %s)",
                    self.device.name,
                    attempt,
                )
                continue
            self.device.set_ble_device(ble_device)
            try:
                await self.device.connect(max_attempts=2)
            except (BleakError, TimeoutError) as err:
                _LOGGER.debug(
                    "%s: reconnect attempt %s failed: %s",
                    self.device.name,
                    attempt,
                    err,
                )
        if self.device.is_connected:
            self.reconnect_count += 1
            _LOGGER.info(
                "%s: reconnected after %s attempt(s)", self.device.name, attempt
            )
