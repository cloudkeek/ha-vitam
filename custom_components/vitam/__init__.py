"""vitam: Home Assistant integration for educational boards with a 5x5 display."""

from __future__ import annotations

from bleak.exc import BleakError
from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .boards import BOARDS_BY_KEY, Board, board_for_name
from .const import (
    CONF_BOARD,
    CONF_DISPLAY_ORIENTATION,
    CONF_LONG_PRESS,
    DOMAIN,
    LONG_PRESS_DEFAULT,
    DisplayOrientation,
    Topic,
)
from .coordinator import VitamCoordinator
from .device import BoardClient

PLATFORMS: list[Platform] = [
    Platform.EVENT,
    Platform.NOTIFY,
    Platform.SENSOR,
    Platform.TEXT,
]

type VitamConfigEntry = ConfigEntry[VitamCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: VitamConfigEntry) -> bool:
    """Set up a board from a config entry."""
    address: str = entry.data[CONF_ADDRESS]

    ble_device = async_ble_device_from_address(hass, address, connectable=True)
    if ble_device is None:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
            translation_placeholders={"address": address},
        )

    board = _board(entry)
    if board is None:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="unknown_board"
        )
    device = BoardClient(ble_device, board)
    device.long_press_threshold = entry.options.get(CONF_LONG_PRESS, LONG_PRESS_DEFAULT)
    try:
        await device.connect()
    except (BleakError, TimeoutError) as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"address": address, "error": str(err)},
        ) from err

    coordinator = VitamCoordinator(hass, entry, device)
    coordinator.display.mode = _display_mode(entry)
    entry.runtime_data = coordinator
    entry.async_on_unload(coordinator.async_start())

    async def _async_stop(_event: Event) -> None:
        await device.disconnect()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )

    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: VitamConfigEntry) -> None:
    """Apply changed options live - no reload, the BLE connection stays up."""
    coordinator = entry.runtime_data
    device = coordinator.device
    device.long_press_threshold = entry.options.get(CONF_LONG_PRESS, LONG_PRESS_DEFAULT)
    coordinator.async_set_display_mode(_display_mode(entry))
    device.notify_listeners(Topic.OPTIONS)


def _board(entry: VitamConfigEntry) -> Board | None:
    """Board from the entry data (fallback: the advertised name in the title)."""
    if (key := entry.data.get(CONF_BOARD)) in BOARDS_BY_KEY:
        return BOARDS_BY_KEY[key]
    return board_for_name(entry.title)


def _display_mode(entry: VitamConfigEntry) -> DisplayOrientation:
    return DisplayOrientation(
        entry.options.get(CONF_DISPLAY_ORIENTATION, DisplayOrientation.NORMAL)
    )


async def async_unload_entry(hass: HomeAssistant, entry: VitamConfigEntry) -> bool:
    """Unload a config entry and free the proxy connection slot."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.device.disconnect()
    return unload_ok
