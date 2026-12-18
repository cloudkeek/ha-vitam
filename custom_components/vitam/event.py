"""Button events of the board (A, B and A+B)."""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.const import CONF_DEVICE_ID, CONF_TYPE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VitamConfigEntry
from .const import EVENT_BUTTON, ButtonEvent, ButtonTarget, Feature, Topic
from .coordinator import VitamCoordinator
from .entity import VitamEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VitamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create button events if the flashed program offers the button service."""
    coordinator = entry.runtime_data
    if Feature.BUTTONS not in coordinator.device.features:
        return
    async_add_entities(VitamButtonEvent(coordinator, target) for target in ButtonTarget)


class VitamButtonEvent(VitamEntity, EventEntity):
    """One button (or both together) as an event entity."""

    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = [event.value for event in ButtonEvent]

    def __init__(self, coordinator: VitamCoordinator, target: ButtonTarget) -> None:
        """Initialize."""
        # Topic.BUTTON is never notified: only connection changes
        # (availability) reach _handle_update, events come via callback.
        super().__init__(coordinator, target.value, Topic.BUTTON)
        self._target = target
        self._attr_translation_key = target.value

    async def async_added_to_hass(self) -> None:
        """Subscribe to button events."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.device.register_button_callback(self._handle_button)
        )

    @callback
    def _handle_button(self, target: ButtonTarget, event: ButtonEvent) -> None:
        if target is not self._target:
            return
        self._trigger_event(event.value)
        self.async_write_ha_state()
        # Device triggers ("Button A short press") listen to this bus event.
        if self.registry_entry is not None and self.registry_entry.device_id:
            self.hass.bus.async_fire(
                EVENT_BUTTON,
                {
                    CONF_DEVICE_ID: self.registry_entry.device_id,
                    CONF_TYPE: f"{target.value}_{event.value}",
                    "entity_id": self.entity_id,
                },
            )
