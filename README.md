# vitam

*Non scholae, sed vitae discimus* – we do not learn for school, but for life.

A Home Assistant integration for the small programming boards that schools use
to teach coding: boards with a 5×5 LED display, two buttons and the
micro:bit Bluetooth profile. The board connects over Bluetooth LE, either
through a local adapter or through any Bluetooth proxy Home Assistant knows
about. It shows up as a device with sensors, buttons and its display as a
notification target.

> **Status:** early development, public beta. Installable as a HACS custom
> repository; not yet in the HACS default store.
> This is an independent hobby project. It is not affiliated with, endorsed by
> or supported by the makers of the boards.

## What works today

- Automatic discovery and setup via Home Assistant's Bluetooth integration
- Temperature (smoothed, the board itself only reports whole degrees)
- Orientation (lying flat, standing, upside down, tilted left/right)
- Raw acceleration (disabled by default)
- Buttons A, B and A+B as event entities (short press on release, long press
  while held) and as device triggers in the automation editor
- The 5×5 display as a notification target: scrolling text, standing
  characters, icons and free patterns, optionally rotated by 180°
- Diagnostics: connection path, signal strength, last message, diagnostics
  download for bug reports (addresses are redacted)
- Automatic reconnect after resets, proxy restarts or a silent connection

Planned: more sensors and the RGB LEDs via a small companion program.

## Quick start

1. **Flash the board.** Pick the folder for your board in
   [`boards/`](boards/), download its `vitam-basis.hex`, connect the board via
   USB and drag the file onto the drive that appears. The display shows a
   heart, then a sad face: the program runs and waits for Home Assistant.
2. **Check Bluetooth in Home Assistant.** You need either a local Bluetooth
   adapter or a Bluetooth proxy that supports *active connections* (for
   ESPHome proxies: `active: true`). A proxy usually handles only a few
   connections at the same time (ESPHome: 3).
3. **Install the integration.** In HACS: *⋮ → Custom repositories*, add
   `https://github.com/cloudkeek/ha-vitam` with type *Integration*, then
   download *vitam* and restart Home Assistant. Without HACS: copy
   `custom_components/vitam/` into your `config/custom_components/`
   folder and restart.
4. **Add the board.** It appears under *Settings → Devices & services →
   Discovered* under its own name followed by five letters, e.g. `[zogav]`.
   The letters identify your board. Click *Add*. If nothing shows up, use
   *Add integration → vitam* to pick it from the list of visible boards.
5. A check mark on the display means connected. From now on the display
   belongs to Home Assistant.

Want to use the sensors in your own MakeCode program? See the README in your
board's folder under [`boards/`](boards/).

## Buttons

Each button shows up as an event entity: *Button A*, *Button B* and
*Buttons A+B*. When both buttons go down together, only *Buttons A+B* fires.

- **Short press** fires when the button is released.
- **Long press** fires while the button is still held, after 1 s by default.
  You can change the time in the integration's options.

In the automation editor, choose *Device* as the trigger, pick the board and
then e.g. *Button A pressed briefly*. No YAML needed.

**Blueprint:** [Button toggles a light](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcloudkeek%2Fha-vitam%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvitam%2Fbutton_toggles_light.yaml). It
imports into your Home Assistant with one click.

## Display

- **Notification:** `notify.send_message` to the *Display* entity. Text with
  several characters scrolls once; a single character (e.g. `W`) stands
  still until something else is shown.
- **Display text:** type directly in the dashboard; an empty text clears.
  The field empties itself once a text has scrolled through.
- **Actions:** `vitam.show_icon` (heart, check mark, cross, arrows,
  bell, house, …), `vitam.show_pattern` (25 LEDs row by row, `#` on
  and `.` off) and `vitam.clear_display`. Icons and patterns accept an
  optional `duration` in seconds.
- Standing content comes back after a connection loss.
- **Mounted upside down?** Set *Display orientation* in the options to
  *Rotated 180°* or *Automatic* (follows the orientation sensor). Images and
  text are turned, and buttons A and B swap so that A stays on the left.
  Rotated text is drawn by the integration column by column, which is a bit
  slower than the board's own scrolling.

```yaml
actions:
  - action: vitam.show_icon
    target:
      entity_id: notify.my_board_display  # your board's display entity
    data:
      icon: bell
      duration: 30
```

**Blueprint:** [Washing machine done](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcloudkeek%2Fha-vitam%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvitam%2Fwasher_done.yaml) shows
`W` until button A is pressed.

## Compatibility

The supported boards and their companion programs are listed in
[`boards/`](boards/). Each board runs a small MakeCode program that starts the
Bluetooth services. Adding another board with the same Bluetooth profile is
mostly a new entry in `custom_components/vitam/boards.py` plus its program.

## Troubleshooting

**The board is not discovered.**
- The program needs the open Bluetooth configuration ("No Pairing Required",
  see the README in your board's folder). Without it the board requires
  pairing and stays invisible.
- The Radio extension must not be part of the program, since Bluetooth and Radio
  cannot run at the same time.
- Check that the board is in range of an adapter or proxy that supports active
  connections and still has a free connection slot.

**The entities are briefly "unavailable", often at night.**
This is usually the Bluetooth proxy restarting, for example while installing a
firmware update. The integration reconnects on its own, typically within a few
seconds. The gap shows up correctly as "unavailable" in the history.

**Automations fire after a reconnect.**
After a reconnect, every entity goes from `unavailable` back to its value. A
state trigger without a `from:` therefore fires. Exclude those transitions:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.my_board_orientation  # your board's orientation
    to: usb_down
    not_from:
      - unavailable
      - unknown
```

**Reporting a bug.** Please open an issue and attach the diagnostics download
from the device page (*⋮ → Download diagnostics*). Addresses are redacted
there. Please do not paste raw logs that contain Bluetooth addresses or IP
addresses.

## How this project is built

This project is developed by one person together with an AI assistant
([Claude](https://claude.ai) by Anthropic). We want to be open about that:

- **Claude writes most of the code, tests and documentation.** It works on
  feature branches and opens pull requests under its own Git identity
  (`Claude`), so the history shows who wrote what.
- **The maintainer decides.** Planning happens together; every change that
  affects how the integration behaves on real hardware is tested on a real
  board and merged by the maintainer. Claude may merge pure code or
  documentation changes once all automated checks pass.
- **Automated checks guard every change:** unit tests with a simulated board,
  `ruff`, `hassfest` and the HACS validation run on each pull request.
- **Hardware testing is human:** flashing boards, long-running stability tests
  and real-world use are done by the maintainer and beta testers.

If you find a bug, please open an issue with the diagnostics download attached.
Whether a line was written by a human or an AI does not change how seriously we
take it.

## License

[Apache-2.0](LICENSE)
