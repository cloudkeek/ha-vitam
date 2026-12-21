"""Constants for the vitam integration.

Keep this module free of Home Assistant imports: device.py uses it, and
device.py is meant to move into a standalone library later (roadmap 6c).
"""

from __future__ import annotations

from enum import StrEnum

DOMAIN = "vitam"
CONF_BOARD = "board"  # config entry data: key of the board (boards.py)

# Pauses (s) between reconnect attempts after an unexpected disconnect;
# the last value repeats. A reset board is back after ~2 s.
RECONNECT_DELAYS: tuple[float, ...] = (2, 5, 10, 30, 60)

# Accelerometer notification period (ms). The device default is 20 ms, which
# would flood the proxy. Allowed: 1, 2, 5, 10, 20, 80, 160, 640.
ACCELEROMETER_PERIOD_MS = 640

# Orientation hysteresis (milli-g). A new orientation needs its gravity axis
# above the threshold AND clearly ahead of the runner-up axis; otherwise the
# previous orientation is kept. 800 mg ≈ within 37° of the axis. (700 mg was
# too low: at 45° two axes read ~707 mg and the state flickered.)
ORIENTATION_THRESHOLD_MG = 800
ORIENTATION_MARGIN_MG = 150
# A new orientation must be seen this many times in a row before it counts
# (debounce: turning the board passes through in-between positions).
# At 640 ms per sample, 2 samples ≈ 1.3 s.
ORIENTATION_CONFIRM_SAMPLES = 2

# Raw acceleration sensors write their state at most this often (s).
ACCELERATION_MIN_INTERVAL = 5.0

# The diagnostic "last message" timestamp writes at most this often (s);
# every notification would mean thousands of database rows per day.
LAST_SEEN_MIN_INTERVAL = 60.0

# Options
CONF_TEMPERATURE_OFFSET = "temperature_offset"
CONF_LONG_PRESS = "long_press_seconds"
CONF_DISPLAY_ORIENTATION = "display_orientation"

# Buttons: a press counts as long once held this long (s). Measured by the
# integration itself - the firmware's own "long" value (2) is ignored, its
# threshold is unclear and cannot be changed (PoC 13.12.2026: no "long"
# after 1.5 s).
LONG_PRESS_DEFAULT = 1.0
LONG_PRESS_MIN = 0.5
LONG_PRESS_MAX = 3.0

# Display
DISPLAY_TEXT_MAX = 20  # LED text characteristic: at most 20 bytes
SCROLL_FRAME_DELAY = 0.15  # s per column when the integration scrolls itself
# The firmware scrolls 6 columns per character, plus 6 until the display is blank.
FIRMWARE_CHAR_TIME = 6 * 0.12  # s
# The base program shows a check mark for 0.5 s after connecting and then
# clears the display - wait longer before restoring our content.
DISPLAY_RESTORE_DELAY = 1.5

# Bus event fired for every button event; device triggers listen to it.
EVENT_BUTTON = f"{DOMAIN}_button"

# Temperature notification period written to the device (ms).
# The chip temperature changes slowly; 10 s is plenty and saves airtime.
TEMPERATURE_PERIOD_MS = 10_000

# Temperature smoothing. The device only reports whole °C, so near a boundary
# the raw value flips (15, 16, 15, ...) every few seconds. We average the last
# TEMPERATURE_WINDOW samples (30 x 10 s = 5 min), recompute every
# TEMPERATURE_PUBLISH_EVERY samples (1 min) and only publish a new value if it
# moved by at least TEMPERATURE_MIN_CHANGE °C.
TEMPERATURE_WINDOW = 30
TEMPERATURE_PUBLISH_EVERY = 6
TEMPERATURE_MIN_CHANGE = 0.2

# Watchdog: a connection that is "up" but delivers no notifications for this
# long (s) is treated as dead and rebuilt. Only used when the program offers
# a periodic service (temperature every 10 s, accelerometer every 640 ms);
# buttons alone send nothing while idle.
WATCHDOG_TIMEOUT = 60.0
WATCHDOG_CHECK_INTERVAL = 15.0


def _mb(short: str) -> str:
    """Expand a micro:bit profile short UUID (e.g. 'E95D6100')."""
    return f"{short}-251d-470a-a062-fa1922dfa9a8".lower()


def _sig(short: str) -> str:
    """Expand a Bluetooth SIG 16-bit UUID (e.g. '2A24')."""
    return f"0000{short}-0000-1000-8000-00805f9b34fb".lower()


# Device Information service (Bluetooth SIG)
DEVICE_INFO_SERVICE = _sig("180A")
MODEL_NUMBER_CHAR = _sig("2A24")
SERIAL_NUMBER_CHAR = _sig("2A25")
FIRMWARE_REVISION_CHAR = _sig("2A26")

# micro:bit Bluetooth profile (verified in PoC 1.2)
TEMPERATURE_SERVICE = _mb("E95D6100")
TEMPERATURE_DATA_CHAR = _mb("E95D9250")
TEMPERATURE_PERIOD_CHAR = _mb("E95D1B25")

BUTTON_SERVICE = _mb("E95D9882")
BUTTON_A_CHAR = _mb("E95DDA90")
BUTTON_B_CHAR = _mb("E95DDA91")

LED_SERVICE = _mb("E95DD91D")
LED_TEXT_CHAR = _mb("E95D93EE")
LED_MATRIX_CHAR = _mb("E95D7B77")
LED_SCROLL_DELAY_CHAR = _mb("E95D0D2D")

ACCELEROMETER_SERVICE = _mb("E95D0753")
ACCELEROMETER_DATA_CHAR = _mb("E95DCA4B")
ACCELEROMETER_PERIOD_CHAR = _mb("E95DFB24")

UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"


class Feature(StrEnum):
    """Capabilities detected from the GATT services the flashed program offers."""

    TEMPERATURE = "temperature"
    BUTTONS = "buttons"
    LED = "led"
    ACCELEROMETER = "accelerometer"
    UART = "uart"


SERVICE_FEATURES: dict[str, Feature] = {
    TEMPERATURE_SERVICE: Feature.TEMPERATURE,
    BUTTON_SERVICE: Feature.BUTTONS,
    LED_SERVICE: Feature.LED,
    ACCELEROMETER_SERVICE: Feature.ACCELEROMETER,
    UART_SERVICE: Feature.UART,
}


class ButtonTarget(StrEnum):
    """Which button(s) an event belongs to (also entity keys)."""

    A = "button_a"
    B = "button_b"
    AB = "button_ab"  # both pressed together


class ButtonEvent(StrEnum):
    """What happened (also the event entity's event types)."""

    SHORT_PRESS = "short_press"  # fired on release
    LONG_PRESS = "long_press"  # fired while still held, after the threshold


class DisplayOrientation(StrEnum):
    """How the display is mounted (option)."""

    NORMAL = "normal"
    ROTATED = "rotated"  # upside down, e.g. wall case with the cable below
    AUTO = "auto"  # rotated while the orientation sensor reports usb_down


class Topic(StrEnum):
    """What changed - lets entities skip updates that do not concern them."""

    CONNECTION = "connection"  # delivered to every listener
    TEMPERATURE = "temperature"
    ACCELERATION = "acceleration"
    ORIENTATION = "orientation"
    OPTIONS = "options"
    ACTIVITY = "activity"  # any notification arrived (sign of life)
    BUTTON = "button"  # never notified: button events use their own callbacks
    DISPLAY = "display"  # text shown on the display changed


class Orientation(StrEnum):
    """How the board is positioned, named by what points up."""

    DISPLAY_UP = "display_up"  # lying flat, display facing up
    DISPLAY_DOWN = "display_down"  # lying flat, display facing down
    USB_UP = "usb_up"  # standing, USB port on top (normal reading position)
    USB_DOWN = "usb_down"  # standing upside down (e.g. wall case, cable below)
    TILT_LEFT = "tilt_left"
    TILT_RIGHT = "tilt_right"
