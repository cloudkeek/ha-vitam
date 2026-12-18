"""Base entity for the boards."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, Topic
from .coordinator import VitamCoordinator


class VitamEntity(Entity):
    """Push-updated entity bound to one board."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, coordinator: VitamCoordinator, key: str, topic: Topic | None
    ) -> None:
        """Initialize. `topic` selects which device updates reach this entity."""
        self.coordinator = coordinator
        self._topic = topic
        device = coordinator.device
        self._attr_unique_id = f"{device.address}-{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            name=coordinator.entry.title,
            manufacturer=device.board.manufacturer,
            model=device.info.model or device.board.model,
            sw_version=device.info.firmware,
            serial_number=device.info.serial,
        )

    @property
    def available(self) -> bool:
        """Available while connected."""
        return self.coordinator.available

    async def async_added_to_hass(self) -> None:
        """Subscribe to device updates for our topic (+ connection changes)."""
        self.async_on_remove(
            self.coordinator.device.register_callback(self._handle_update, self._topic)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
