# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [SemVer](https://semver.org/).

## [0.6.1] - 2026-12-22

### Fixed
- BBC micro:bit: orientation "USB up" and "USB down" were swapped, which also
  turned the display the wrong way with *Display orientation* = *Automatic*.
- Text on a rotated display keeps its lower-case letters.
- "Display text" empties itself once a text has scrolled through, so the same
  text can be sent again.

### Added
- Ready-made program `boards/microbit/vitam-basis.hex` for the BBC micro:bit.

### Changed
- BBC micro:bit V2: temperature, buttons and orientation checked on hardware.

## [0.6.0] - 2026-12-19

First public release.

### Added
- Bluetooth discovery and setup for boards with the micro:bit Bluetooth
  profile (see `boards/`), through a local adapter or any Bluetooth proxy.
- Persistent connection with automatic reconnect after resets, proxy restarts
  or a silent connection (watchdog).
- Sensors: temperature (smoothed, adjustable offset), orientation, raw
  acceleration (disabled by default).
- Buttons: event entities "Button A", "Button B" and "Buttons A+B" with
  `short_press` (on release) and `long_press` (while held, adjustable
  threshold); device triggers for the automation editor.
- Display: "Display" as a notification target (text scrolls, a single
  character stands still), "Display text" for the dashboard, actions
  `vitam.show_icon`, `vitam.show_pattern` and `vitam.clear_display`, option
  "Display orientation" (normal, rotated 180°, automatic) with matching button
  swap, restore after reconnect.
- Diagnostics: connection path, signal strength, last message, diagnostics
  download with redacted addresses.
- Blueprints "Button toggles a light" and "Washing machine done".
- Companion programs per board in `boards/`.
