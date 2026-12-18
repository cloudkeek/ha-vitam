"""Diagnostics download for bug reports (device page → Download diagnostics)."""

from __future__ import annotations

import time
from typing import Any

from homeassistant.components.bluetooth import async_last_service_info
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from . import VitamConfigEntry

# Reports get posted publicly in GitHub issues. "source" and
# "connected_via_source" are the Bluetooth addresses of the proxy/adapter.
TO_REDACT = {CONF_ADDRESS, "serial", "source", "connected_via_source"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VitamConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    device = coordinator.device
    last = async_last_service_info(hass, device.address, connectable=True)

    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "device": {
                "address": device.address,
                "name": device.name,
                "board": device.board.key,
                "connected": device.is_connected,
                "features": sorted(device.features),
                "model": device.info.model,
                "firmware": device.info.firmware,
                "serial": device.info.serial,
                "temperature": device.temperature,
                "temperature_raw": device.temperature_raw,
                "acceleration_mg": device.acceleration,
                "orientation": device.orientation,
            },
            "connection": {
                "connected_via": coordinator.connected_via,
                "connected_via_source": coordinator.connected_via_source,
                "rssi_at_connect": coordinator.rssi_at_connect,
                "reconnect_count": coordinator.reconnect_count,
                "stall_count": coordinator.stall_count,
                "seconds_since_last_data": (
                    round(silent, 1)
                    if (silent := device.seconds_since_seen()) is not None
                    else None
                ),
            },
            "last_advertisement": (
                {
                    "source": last.source,
                    "rssi": last.rssi,
                    "connectable": last.connectable,
                    "age_seconds": round(time.monotonic() - last.time, 1),
                }
                if last is not None
                else None
            ),
        },
        TO_REDACT,
    )
