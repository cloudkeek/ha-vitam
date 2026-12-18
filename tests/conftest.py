"""Shared fixtures for the vitam tests."""

from __future__ import annotations

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak

from custom_components.vitam.boards import BOARDS, Board

BOARD_ADDRESS = "F1:23:45:67:89:AB"
# The board the integration was first verified with; names come from the
# board table so that tests do not hard-code board names.
BOARD: Board = BOARDS[0]
BOARD_NAME = f"{BOARD.name_prefix} [zogav]"


def board_name(board: Board, code: str = "zogav") -> str:
    """Advertised name of a board, e.g. '<prefix> [zogav]'."""
    return f"{board.name_prefix} [{code}]"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations in all tests."""
    return


@pytest.fixture(autouse=True)
def mock_bluetooth(enable_bluetooth):
    """Set up a mocked Bluetooth stack for all tests."""
    return


def make_service_info(
    name: str = BOARD_NAME, address: str = BOARD_ADDRESS
) -> BluetoothServiceInfoBleak:
    """Build a fake advertisement as HA would deliver it."""
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data={},
        service_data={},
        service_uuids=[],
        source="local",
        device=BLEDevice(address, name, None),
        advertisement=AdvertisementData(
            local_name=name,
            manufacturer_data={},
            service_data={},
            service_uuids=[],
            tx_power=None,
            rssi=-60,
            platform_data=(),
        ),
        connectable=True,
        time=0,
        tx_power=None,
    )
