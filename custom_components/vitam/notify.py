"""Display as a notification target, plus display actions."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.notify import NotifyEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VitamConfigEntry
from .const import DOMAIN, Feature, Topic
from .coordinator import VitamCoordinator
from .device import BoardNotConnectedError
from .display import ICONS, InvalidPatternError, glyph_to_rows, parse_pattern
from .entity import VitamEntity

PARALLEL_UPDATES = 1  # one display write at a time

ATTR_DURATION = "duration"
ATTR_ICON = "icon"
ATTR_PATTERN = "pattern"

SERVICE_SHOW_ICON = "show_icon"
SERVICE_SHOW_PATTERN = "show_pattern"
SERVICE_CLEAR_DISPLAY = "clear_display"

_DURATION = vol.All(vol.Coerce(float), vol.Range(min=0.5, max=3600))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VitamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the display entity if the program offers the LED service."""
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SHOW_ICON,
        {
            vol.Required(ATTR_ICON): vol.In(sorted(ICONS)),
            vol.Optional(ATTR_DURATION): _DURATION,
        },
        "async_show_icon",
    )
    platform.async_register_entity_service(
        SERVICE_SHOW_PATTERN,
        {
            vol.Required(ATTR_PATTERN): cv.string,
            vol.Optional(ATTR_DURATION): _DURATION,
        },
        "async_show_pattern",
    )
    platform.async_register_entity_service(
        SERVICE_CLEAR_DISPLAY, {}, "async_clear_display"
    )

    coordinator = entry.runtime_data
    if Feature.LED in coordinator.device.features:
        async_add_entities([VitamDisplayNotify(coordinator)])


def not_connected_error() -> HomeAssistantError:
    """Error for writes while the board is not connected."""
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key="not_connected"
    )


class VitamDisplayNotify(VitamEntity, NotifyEntity):
    """Messages scroll over the display; one character stands still."""

    _attr_translation_key = "display"

    def __init__(self, coordinator: VitamCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "display", Topic.DISPLAY)

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show the message (the title is ignored - 25 LEDs are enough)."""
        try:
            await self.coordinator.display.show_text(message)
        except BoardNotConnectedError as err:
            raise not_connected_error() from err

    async def async_show_icon(self, icon: str, **kwargs: Any) -> None:
        """Show a predefined icon."""
        try:
            await self.coordinator.display.show_image(
                glyph_to_rows(ICONS[icon]), kwargs.get(ATTR_DURATION)
            )
        except BoardNotConnectedError as err:
            raise not_connected_error() from err

    async def async_show_pattern(self, pattern: str, **kwargs: Any) -> None:
        """Show a free 5x5 pattern."""
        try:
            rows = parse_pattern(pattern)
        except InvalidPatternError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_pattern"
            ) from err
        try:
            await self.coordinator.display.show_image(rows, kwargs.get(ATTR_DURATION))
        except BoardNotConnectedError as err:
            raise not_connected_error() from err

    async def async_clear_display(self) -> None:
        """Clear the display."""
        try:
            await self.coordinator.display.clear()
        except BoardNotConnectedError as err:
            raise not_connected_error() from err
