"""Config flow for the boards: Bluetooth discovery plus a device picker."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, UnitOfTemperature, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .boards import board_for_name
from .const import (
    CONF_BOARD,
    CONF_DISPLAY_ORIENTATION,
    CONF_LONG_PRESS,
    CONF_TEMPERATURE_OFFSET,
    DOMAIN,
    LONG_PRESS_DEFAULT,
    LONG_PRESS_MAX,
    LONG_PRESS_MIN,
    DisplayOrientation,
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_TEMPERATURE_OFFSET, default=0.0): NumberSelector(
            NumberSelectorConfig(
                min=-10,
                max=10,
                step=0.5,
                unit_of_measurement=UnitOfTemperature.CELSIUS,
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Optional(CONF_LONG_PRESS, default=LONG_PRESS_DEFAULT): NumberSelector(
            NumberSelectorConfig(
                min=LONG_PRESS_MIN,
                max=LONG_PRESS_MAX,
                step=0.1,
                unit_of_measurement=UnitOfTime.SECONDS,
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Optional(
            CONF_DISPLAY_ORIENTATION, default=DisplayOrientation.NORMAL.value
        ): SelectSelector(
            SelectSelectorConfig(
                options=[mode.value for mode in DisplayOrientation],
                translation_key=CONF_DISPLAY_ORIENTATION,
                mode=SelectSelectorMode.LIST,
            )
        ),
    }
)


def is_board(service_info: BluetoothServiceInfoBleak) -> bool:
    """Return True if the advertisement belongs to a supported board."""
    return board_for_name(service_info.name) is not None


def _entry_data(address: str, name: str | None) -> dict[str, str]:
    board = board_for_name(name)
    assert board is not None  # only supported boards get this far
    return {CONF_ADDRESS: address, CONF_BOARD: board.key}


class VitamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a board."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options: temperature offset, long-press threshold, display orientation."""
        return VitamOptionsFlow()

    def __init__(self) -> None:
        """Initialize."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """A board showed up via Bluetooth discovery (local adapter or proxy)."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if not is_board(discovery_info):
            return self.async_abort(reason="not_supported")
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered board."""
        assert self._discovery_info is not None
        info = self._discovery_info
        if user_input is not None:
            return self.async_create_entry(
                title=info.name, data=_entry_data(info.address, info.name)
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": info.name},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick one of the boards Home Assistant currently sees."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            name = self._discovered[address]
            return self.async_create_entry(title=name, data=_entry_data(address, name))

        configured = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in configured or info.address in self._discovered:
                continue
            if is_board(info):
                self._discovered[info.address] = info.name

        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            address: f"{name} ({address})"
                            for address, name in self._discovered.items()
                        }
                    )
                }
            ),
        )


class VitamOptionsFlow(OptionsFlow):
    """Options for one board - applied live without reconnecting."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
