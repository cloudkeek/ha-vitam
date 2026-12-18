"""Tests for the vitam config flow."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vitam.boards import BOARDS
from custom_components.vitam.const import (
    CONF_BOARD,
    CONF_DISPLAY_ORIENTATION,
    CONF_LONG_PRESS,
    CONF_TEMPERATURE_OFFSET,
    DOMAIN,
)

from .conftest import BOARD, BOARD_ADDRESS, BOARD_NAME, board_name, make_service_info


@pytest.fixture
def mock_setup_entry():
    """Do not really connect when an entry gets created."""
    with patch("custom_components.vitam.async_setup_entry", return_value=True) as mock:
        yield mock


async def test_bluetooth_discovery(hass: HomeAssistant, mock_setup_entry) -> None:
    """A discovered board can be added with one click."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=make_service_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == BOARD_NAME
    assert result["data"] == {CONF_ADDRESS: BOARD_ADDRESS, CONF_BOARD: BOARD.key}
    assert result["result"].unique_id == BOARD_ADDRESS


async def test_bluetooth_already_configured(hass: HomeAssistant) -> None:
    """A board that is already set up is not offered again."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=BOARD_ADDRESS,
        data={CONF_ADDRESS: BOARD_ADDRESS},
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=make_service_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_bluetooth_not_a_board(hass: HomeAssistant) -> None:
    """Foreign devices are rejected even if they slipped through the matcher."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=make_service_info(name="Wireless headphones [tazip]"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_user_picks_device(hass: HomeAssistant, mock_setup_entry) -> None:
    """The user step lists visible boards only."""
    with patch(
        "custom_components.vitam.config_flow.async_discovered_service_info",
        return_value=[
            make_service_info(),
            make_service_info(name="Some speaker", address="AA:BB:CC:DD:EE:FF"),
        ],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: BOARD_ADDRESS}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == BOARD_NAME
    assert result["data"] == {CONF_ADDRESS: BOARD_ADDRESS, CONF_BOARD: BOARD.key}


async def test_user_no_devices(hass: HomeAssistant) -> None:
    """Abort with a helpful message if no board is visible."""
    with patch(
        "custom_components.vitam.config_flow.async_discovered_service_info",
        return_value=[],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_options_temperature_offset(hass: HomeAssistant) -> None:
    """Temperature offset and long-press threshold can be set in the options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=BOARD_ADDRESS,
        data={CONF_ADDRESS: BOARD_ADDRESS},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_TEMPERATURE_OFFSET: -3.5, CONF_LONG_PRESS: 1.5}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_TEMPERATURE_OFFSET: -3.5,
        CONF_LONG_PRESS: 1.5,
        CONF_DISPLAY_ORIENTATION: "normal",
    }


@pytest.mark.parametrize("board", BOARDS, ids=lambda board: board.key)
async def test_every_board_is_discovered(
    hass: HomeAssistant, mock_setup_entry, board
) -> None:
    """Each board in the table is recognized and stored with its key."""
    name = board_name(board, "tuvot")
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=make_service_info(name=name),
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == name
    assert result["data"][CONF_BOARD] == board.key
