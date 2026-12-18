"""Setup, reconnect, options and unload with a simulated board (no real BLE)."""

from __future__ import annotations

import time
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.device_automation import DeviceAutomationType
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_get_device_automations,
    async_mock_service,
)

from custom_components.vitam.const import (
    CONF_BOARD,
    CONF_DISPLAY_ORIENTATION,
    CONF_LONG_PRESS,
    CONF_TEMPERATURE_OFFSET,
    DOMAIN,
    EVENT_BUTTON,
    Feature,
    Topic,
)
from custom_components.vitam.coordinator import proxy_display_name
from custom_components.vitam.device import BoardClient, BoardInfo
from custom_components.vitam.device_trigger import TRIGGER_TYPES
from custom_components.vitam.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.vitam.display import (
    BLANK,
    ICONS,
    char_rows,
    glyph_to_rows,
    rotate_180,
)

from .conftest import BOARD, BOARD_ADDRESS, BOARD_NAME, make_service_info

INTEGRATION = "custom_components.vitam"


class FakeBoard(BoardClient):
    """Real listener/state logic, simulated connection."""

    async def connect(self, max_attempts: int = 4) -> None:
        if self.closing:
            return
        self._client = MagicMock(is_connected=True)
        self.features = {
            Feature.TEMPERATURE,
            Feature.ACCELEROMETER,
            Feature.BUTTONS,
            Feature.LED,
        }
        self.display_writes: list[tuple[str, object]] = getattr(
            self, "display_writes", []
        )
        self._reset_buttons()
        self.info = BoardInfo(model=None, firmware="test", serial=None)
        self._add_temperature(26)
        self._set_acceleration((0, 1000, 0), confirmed=True)
        self._mark_alive()
        self.notify_listeners(Topic.CONNECTION)

    async def drop_connection(self) -> None:
        self.simulate_drop()

    async def disconnect(self) -> None:
        self._closing = True
        self._client = None
        self.notify_listeners(Topic.CONNECTION)

    def simulate_drop(self) -> None:
        """Connection lost, e.g. board reset or proxy restart."""
        self._on_disconnected(MagicMock())

    async def write_matrix(self, rows: bytes) -> None:
        """Record instead of writing over Bluetooth."""
        self.display_writes.append(("matrix", bytes(rows)))

    async def write_text(self, text: str) -> None:
        """Record instead of writing over Bluetooth."""
        self.display_writes.append(("text", text))

    def button(self, button: str, value: int) -> None:
        """Simulate a notification from button 'a' or 'b' (0/1/2)."""
        handler = self._on_button_a if button == "a" else self._on_button_b
        handler(MagicMock(), bytearray([value]))


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """A configured board."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=BOARD_NAME,
        unique_id=BOARD_ADDRESS,
        data={CONF_ADDRESS: BOARD_ADDRESS, CONF_BOARD: BOARD.key},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def ble_visible():
    """The board is visible to HA's Bluetooth stack."""
    device = make_service_info().device
    with (
        patch(f"{INTEGRATION}.async_ble_device_from_address", return_value=device),
        patch(
            f"{INTEGRATION}.coordinator.async_ble_device_from_address",
            return_value=device,
        ),
        patch(f"{INTEGRATION}.BoardClient", FakeBoard),
        patch(f"{INTEGRATION}.coordinator.RECONNECT_DELAYS", (0.01,)),
    ):
        yield


def _entity_id(hass: HomeAssistant, key: str, platform: str = "sensor") -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{BOARD_ADDRESS}-{key}"
    )
    assert entity_id is not None
    return entity_id


async def test_setup_creates_entities(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Temperature and orientation show up with values."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    assert float(hass.states.get(_entity_id(hass, "temperature")).state) == 26.0
    assert hass.states.get(_entity_id(hass, "orientation")).state == "usb_up"


async def test_setup_retry_when_not_visible(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """No advertisement seen → retry later instead of failing."""
    with patch(f"{INTEGRATION}.async_ble_device_from_address", return_value=None):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_reconnect_after_drop(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """A dropped connection makes entities unavailable, then reconnects."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    temperature = _entity_id(hass, "temperature")

    # Hold the reconnect loop in its first pause (no timing involved), so the
    # unavailable state can be observed. A 10 ms pause plus a mocked connect
    # made this test flaky in CI (18.12.2026).
    with patch(f"{INTEGRATION}.coordinator.RECONNECT_DELAYS", (3600,)):
        coordinator.device.simulate_drop()
        await hass.async_block_till_done()
        assert hass.states.get(temperature).state == STATE_UNAVAILABLE
        assert not coordinator.device.is_connected

    # An advertisement (or any wake-up) ends the pause immediately.
    coordinator._wake.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.device.is_connected
    assert coordinator.reconnect_count == 1
    assert float(hass.states.get(temperature).state) == 26.0


async def test_options_apply_live(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Changing the offset updates the value without reconnecting."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    hass.config_entries.async_update_entry(
        entry, options={CONF_TEMPERATURE_OFFSET: -3.5}
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(_entity_id(hass, "temperature")).state) == 22.5
    assert entry.state is ConfigEntryState.LOADED


async def test_unload_disconnects(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Unloading frees the proxy slot and stops reconnecting."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert device.closing
    assert not device.is_connected


async def test_watchdog_rebuilds_silent_connection(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Connected but silent for too long → drop and reconnect."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    device = coordinator.device

    # Fresh data: the watchdog leaves the connection alone.
    coordinator._async_check_alive()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.stall_count == 0

    # Pretend the last notification was 2 minutes ago.
    device.last_seen = time.monotonic() - 120
    coordinator._async_check_alive()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert coordinator.stall_count == 1
    assert coordinator.reconnect_count == 1
    assert device.is_connected
    assert device.seconds_since_seen() < 5


async def test_watchdog_ignores_programs_without_pulse(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Buttons/LED only send nothing while idle - no false alarms."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    device = coordinator.device

    device.features = {Feature.BUTTONS, Feature.LED}
    device.last_seen = time.monotonic() - 3600
    coordinator._async_check_alive()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.stall_count == 0
    assert device.is_connected


async def test_last_seen_sensor_disabled_by_default(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """The diagnostic timestamp exists but is off unless enabled."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry_entry = er.async_get(hass).async_get(_entity_id(hass, "last_seen"))
    assert registry_entry is not None
    assert registry_entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION


PROXY_ADDRESS = "1C:4D:66:00:00:01"


@pytest.mark.parametrize(
    ("scanner_name", "expected"),
    [
        (f"Kitchen Show ({PROXY_ADDRESS})", "Kitchen Show"),
        ("hci0 (00:1A:7D:DA:71:13)", "hci0"),
        ("Living room proxy", "Living room proxy"),
        ("Show (upstairs)", "Show (upstairs)"),
        (PROXY_ADDRESS, None),
        ("", None),
        (None, None),
    ],
)
def test_proxy_display_name(scanner_name: str | None, expected: str | None) -> None:
    """The address is cut off; a bare address is not a name."""
    assert proxy_display_name(scanner_name) == expected


@pytest.fixture
def via_proxy():
    """The connection runs over a proxy named 'Kitchen Show'."""
    scanner = MagicMock()
    scanner.name = f"Kitchen Show ({PROXY_ADDRESS})"
    last = MagicMock(source=PROXY_ADDRESS, rssi=-55, connectable=True, time=0)
    with (
        patch(
            f"{INTEGRATION}.coordinator.async_scanner_by_source", return_value=scanner
        ),
        patch(f"{INTEGRATION}.coordinator.async_last_service_info", return_value=last),
        patch(f"{INTEGRATION}.diagnostics.async_last_service_info", return_value=last),
    ):
        yield


async def test_connected_via_state_without_address(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible, via_proxy
) -> None:
    """State shows only the proxy name, the address is an attribute."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(_entity_id(hass, "connected_via"))
    assert state.state == "Kitchen Show"
    assert state.attributes["source"] == PROXY_ADDRESS
    assert PROXY_ADDRESS not in state.state


async def test_diagnostics_redact_proxy_address(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible, via_proxy
) -> None:
    """No Bluetooth address of board or proxy leaks into the download."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    text = repr(diagnostics)
    assert PROXY_ADDRESS not in text
    assert BOARD_ADDRESS not in text
    assert diagnostics["connection"]["connected_via"] == "Kitchen Show"


# ---- buttons ----------------------------------------------------------------


async def test_button_short_press_event(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Press and release A: event entity and bus event report a short press."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    events = async_capture_events(hass, EVENT_BUTTON)

    device.button("a", 1)
    device.button("a", 0)
    await hass.async_block_till_done()

    state = hass.states.get(_entity_id(hass, "button_a", "event"))
    assert state.attributes["event_type"] == "short_press"
    assert hass.states.get(_entity_id(hass, "button_b", "event")).state == "unknown"
    assert len(events) == 1
    assert events[0].data["type"] == "button_a_short_press"


async def test_button_ab_event(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """A and B together end up on the A+B entity only."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    events = async_capture_events(hass, EVENT_BUTTON)

    device.button("a", 1)
    device.button("b", 1)
    device.button("b", 0)
    device.button("a", 0)
    await hass.async_block_till_done()

    assert [event.data["type"] for event in events] == ["button_ab_short_press"]
    state = hass.states.get(_entity_id(hass, "button_ab", "event"))
    assert state.attributes["event_type"] == "short_press"


async def test_button_long_press_uses_option(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Long press fires while held, after the threshold from the options."""
    hass.config_entries.async_update_entry(entry, options={CONF_LONG_PRESS: 2.0})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    assert device.long_press_threshold == 2.0
    events = async_capture_events(hass, EVENT_BUTTON)

    now = [100.0]
    device._clock = lambda: now[0]
    device.button("b", 1)
    now[0] = 102.0
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    assert [event.data["type"] for event in events] == ["button_b_long_press"]

    device.button("b", 0)  # no short press after a long one
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_button_no_ghost_event_after_reconnect(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """A press interrupted by a connection loss fires nothing afterwards."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    events = async_capture_events(hass, EVENT_BUTTON)

    device.button("a", 1)
    device.simulate_drop()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert device.is_connected
    device.button("a", 0)
    await hass.async_block_till_done()
    assert events == []


async def test_button_entities_only_with_button_service(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Programs without the button service get no button entities."""

    original_connect = FakeBoard.connect

    async def connect_without_buttons(self, max_attempts: int = 4) -> None:
        await original_connect(self, max_attempts)
        self.features.discard(Feature.BUTTONS)

    with patch.object(FakeBoard, "connect", connect_without_buttons):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert (
        er.async_get(hass).async_get_entity_id(
            "event", DOMAIN, f"{BOARD_ADDRESS}-button_a"
        )
        is None
    )


async def test_device_triggers(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """The device offers all six button triggers, and they fire."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    device_entry = devices[0]

    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, device_entry.id
    )
    ours = {t["type"] for t in triggers if t["domain"] == DOMAIN}
    assert ours == TRIGGER_TYPES

    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": [
                    {
                        "trigger": "device",
                        "domain": DOMAIN,
                        "device_id": device_entry.id,
                        "type": "button_b_short_press",
                    }
                ],
                "actions": [{"action": "test.automation"}],
            }
        },
    )
    await hass.async_block_till_done()

    device = entry.runtime_data.device
    device.button("a", 1)
    device.button("a", 0)
    await hass.async_block_till_done()
    assert len(calls) == 0

    device.button("b", 1)
    device.button("b", 0)
    await hass.async_block_till_done()
    assert len(calls) == 1


# ---- display ----------------------------------------------------------------

HEART = glyph_to_rows(ICONS["heart"])


@pytest.fixture
async def loaded(hass: HomeAssistant, entry: MockConfigEntry, ble_visible):
    """Set up the entry and return the fake device with a clean write log."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    device.display_writes = []
    return device


async def test_notify_scrolls_text(hass: HomeAssistant, loaded) -> None:
    """notify.send_message hands the text to the firmware."""
    await hass.services.async_call(
        "notify",
        "send_message",
        {"entity_id": _entity_id(hass, "display", "notify"), "message": "Hallo!"},
        blocking=True,
    )
    assert loaded.display_writes == [("text", "Hallo!")]


async def test_show_icon_and_clear(hass: HomeAssistant, loaded) -> None:
    """show_icon draws the icon, clear_display blanks it."""
    display = _entity_id(hass, "display", "notify")
    await hass.services.async_call(
        DOMAIN, "show_icon", {"entity_id": display, "icon": "heart"}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "clear_display", {"entity_id": display}, blocking=True
    )
    assert loaded.display_writes == [("matrix", HEART), ("matrix", BLANK)]


async def test_show_pattern(hass: HomeAssistant, loaded) -> None:
    """A valid pattern is drawn, an invalid one is a validation error."""
    display = _entity_id(hass, "display", "notify")
    await hass.services.async_call(
        DOMAIN,
        "show_pattern",
        {"entity_id": display, "pattern": ".#.#. ##### ##### .###. ..#.."},
        blocking=True,
    )
    assert loaded.display_writes == [("matrix", HEART)]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "show_pattern",
            {"entity_id": display, "pattern": "###"},
            blocking=True,
        )


async def test_text_entity(hass: HomeAssistant, loaded) -> None:
    """Typing a single character shows it standing; the state follows."""
    text = _entity_id(hass, "display_text", "text")
    await hass.services.async_call(
        "text", "set_value", {"entity_id": text, "value": "W"}, blocking=True
    )
    await hass.async_block_till_done()
    assert loaded.display_writes == [("matrix", char_rows("W"))]
    assert hass.states.get(text).state == "W"


async def test_display_restored_after_reconnect(
    hass: HomeAssistant, entry: MockConfigEntry, loaded
) -> None:
    """A standing icon is drawn again after a connection loss."""
    entry.runtime_data.display.restore_delay = 0
    await hass.services.async_call(
        DOMAIN,
        "show_icon",
        {"entity_id": _entity_id(hass, "display", "notify"), "icon": "heart"},
        blocking=True,
    )
    loaded.display_writes.clear()
    loaded.simulate_drop()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert loaded.is_connected
    assert loaded.display_writes == [("matrix", HEART)]


async def test_rotated_option_turns_images_and_swaps_buttons(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Rotated: icons upside down, the left button counts as A."""
    hass.config_entries.async_update_entry(
        entry, options={CONF_DISPLAY_ORIENTATION: "rotated"}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device = entry.runtime_data.device
    device.display_writes = []
    events = async_capture_events(hass, EVENT_BUTTON)

    await hass.services.async_call(
        DOMAIN,
        "show_icon",
        {"entity_id": _entity_id(hass, "display", "notify"), "icon": "heart"},
        blocking=True,
    )
    assert device.display_writes == [("matrix", rotate_180(HEART))]

    device.button("a", 1)  # physical A is now on the right: counts as B
    device.button("a", 0)
    await hass.async_block_till_done()
    assert [event.data["type"] for event in events] == ["button_b_short_press"]


async def test_option_change_redraws(
    hass: HomeAssistant, entry: MockConfigEntry, loaded
) -> None:
    """Switching the orientation option redraws a standing icon at once."""
    await hass.services.async_call(
        DOMAIN,
        "show_icon",
        {"entity_id": _entity_id(hass, "display", "notify"), "icon": "heart"},
        blocking=True,
    )
    hass.config_entries.async_update_entry(
        entry, options={CONF_DISPLAY_ORIENTATION: "rotated"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert loaded.display_writes[-1] == ("matrix", rotate_180(HEART))


async def test_device_info_from_board_table(
    hass: HomeAssistant, entry: MockConfigEntry, ble_visible
) -> None:
    """Manufacturer and model come from the board table."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert devices[0].manufacturer == BOARD.manufacturer
    assert devices[0].model == BOARD.model
    assert devices[0].name == BOARD_NAME
