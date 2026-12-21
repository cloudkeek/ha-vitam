"""Type a text for the display directly in the dashboard."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VitamConfigEntry
from .const import DISPLAY_TEXT_MAX, Feature, Topic
from .coordinator import VitamCoordinator
from .device import BoardNotConnectedError
from .entity import VitamEntity
from .notify import not_connected_error

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VitamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the text entity if the program offers the LED service."""
    coordinator = entry.runtime_data
    if Feature.LED in coordinator.device.features:
        async_add_entities([VitamDisplayText(coordinator)])


class VitamDisplayText(VitamEntity, TextEntity):
    """What the display shows; setting it shows a new text."""

    _attr_translation_key = "display_text"
    _attr_native_min = 0
    _attr_native_max = DISPLAY_TEXT_MAX
    _attr_mode = TextMode.TEXT

    def __init__(self, coordinator: VitamCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator, "display_text", Topic.DISPLAY)

    @property
    def native_value(self) -> str | None:
        """Text on the display; empty once it has scrolled through.

        The frontend only sends changed values: if the text stayed, the same
        text could not be entered twice.
        """
        return self.coordinator.display.last_text or ""

    async def async_set_value(self, value: str) -> None:
        """Show the text; an empty text clears the display."""
        try:
            await self.coordinator.display.show_text(value)
        except BoardNotConnectedError as err:
            raise not_connected_error() from err
