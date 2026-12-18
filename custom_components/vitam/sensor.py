"""Sensors for the boards."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import VitamConfigEntry
from .const import (
    ACCELERATION_MIN_INTERVAL,
    CONF_TEMPERATURE_OFFSET,
    LAST_SEEN_MIN_INTERVAL,
    Feature,
    Orientation,
    Topic,
)
from .coordinator import VitamCoordinator
from .entity import VitamEntity

PARALLEL_UPDATES = 0

STANDARD_GRAVITY = 9.80665
UNIT_ACCELERATION = "m/s²"


@dataclass(frozen=True, kw_only=True)
class VitamSensorEntityDescription(SensorEntityDescription):
    """Describes a sensor of the board."""

    feature: Feature | None  # None = always present
    topic: Topic | None  # None = every device update
    value_fn: Callable[[VitamCoordinator], StateType]
    attrs_fn: Callable[[VitamCoordinator], dict[str, Any]] | None = None
    throttle: float = 0.0  # min seconds between state writes


def _temperature(coordinator: VitamCoordinator) -> StateType:
    if (value := coordinator.device.temperature) is None:
        return None
    offset = coordinator.entry.options.get(CONF_TEMPERATURE_OFFSET, 0.0)
    return round(value + offset, 1)


def _axis(index: int) -> Callable[[VitamCoordinator], StateType]:
    def _value(coordinator: VitamCoordinator) -> StateType:
        if (acc := coordinator.device.acceleration) is None:
            return None
        return round(acc[index] * STANDARD_GRAVITY / 1000, 2)

    return _value


def _orientation(coordinator: VitamCoordinator) -> StateType:
    orientation = coordinator.device.orientation
    return orientation.value if orientation is not None else None


SENSORS: tuple[VitamSensorEntityDescription, ...] = (
    VitamSensorEntityDescription(
        key="temperature",
        feature=Feature.TEMPERATURE,
        topic=Topic.TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=_temperature,
    ),
    VitamSensorEntityDescription(
        key="orientation",
        translation_key="orientation",
        feature=Feature.ACCELEROMETER,
        topic=Topic.ORIENTATION,
        device_class=SensorDeviceClass.ENUM,
        options=[o.value for o in Orientation],
        value_fn=_orientation,
    ),
    *(
        VitamSensorEntityDescription(
            key=f"acceleration_{axis}",
            translation_key=f"acceleration_{axis}",
            feature=Feature.ACCELEROMETER,
            topic=Topic.ACCELERATION,
            state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=UNIT_ACCELERATION,
            suggested_display_precision=2,
            entity_registry_enabled_default=False,
            throttle=ACCELERATION_MIN_INTERVAL,
            value_fn=_axis(index),
        )
        for index, axis in enumerate("xyz")
    ),
    VitamSensorEntityDescription(
        key="connected_via",
        translation_key="connected_via",
        feature=None,
        topic=Topic.CONNECTION,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda coordinator: coordinator.connected_via,
        # The address stays out of the state, so it does not show up in
        # logbook excerpts that end up in public issues.
        attrs_fn=lambda coordinator: {"source": coordinator.connected_via_source},
    ),
    VitamSensorEntityDescription(
        key="rssi",
        translation_key="rssi",
        feature=None,
        topic=Topic.CONNECTION,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda coordinator: coordinator.rssi_at_connect,
    ),
    VitamSensorEntityDescription(
        key="last_seen",
        translation_key="last_seen",
        feature=None,
        topic=Topic.ACTIVITY,
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        throttle=LAST_SEEN_MIN_INTERVAL,
        value_fn=lambda coordinator: coordinator.device.last_seen_utc,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VitamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create sensors for the services the flashed program offers."""
    coordinator = entry.runtime_data
    features = coordinator.device.features
    async_add_entities(
        VitamSensor(coordinator, description)
        for description in SENSORS
        if description.feature is None or description.feature in features
    )


class VitamSensor(VitamEntity, SensorEntity):
    """A sensor of the board."""

    entity_description: VitamSensorEntityDescription

    def __init__(
        self,
        coordinator: VitamCoordinator,
        description: VitamSensorEntityDescription,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key, description.topic)
        self.entity_description = description
        self._last_write = 0.0
        self._last_available: bool | None = None

    @property
    def native_value(self) -> StateType:
        """Return the current value."""
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, if the sensor has any."""
        if (attrs_fn := self.entity_description.attrs_fn) is None:
            return None
        return attrs_fn(self.coordinator)

    @callback
    def _handle_update(self) -> None:
        """Write state, rate-limited for chatty sensors (not for availability)."""
        now = time.monotonic()
        available = self.available
        if (
            self.entity_description.throttle
            and available == self._last_available
            and now - self._last_write < self.entity_description.throttle
        ):
            return
        self._last_write = now
        self._last_available = available
        self.async_write_ha_state()
