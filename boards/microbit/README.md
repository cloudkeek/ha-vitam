# vitam-basis – BBC micro:bit program for Home Assistant

> **Status:** tested on a micro:bit V2.21.

**Quick start:** drag [`vitam-basis.hex`](vitam-basis.hex) onto the `MICROBIT`
drive. Building it yourself is only needed if you want to change it.

## What the display shows

| Display | Meaning |
|---|---|
| ♥ (1 s) | program started |
| ☹ | not connected to Home Assistant |
| ✓ (0.5 s) | connected – the display now belongs to Home Assistant |

## Building it (MakeCode)

1. Open <https://makecode.microbit.org>, new project.
2. *Extensions* → add **bluetooth** (MakeCode asks to remove **radio** – confirm;
   both cannot be used at the same time).
3. Switch to the JavaScript view and paste `main.ts`.
4. ⚙ → *Project Settings* → **No Pairing Required: Anyone can connect via
   Bluetooth** → *Save*. This writes the same `"yotta"` block as in the
   `pxt.json` in this folder. Without it the board requires pairing and stays
   invisible to Home Assistant.
5. *Download* → `.hex` file, drag it onto the `MICROBIT` drive.

The micro:bit V2 is recommended. On the V1 the Bluetooth stack leaves little
memory for your own program.

## Using it in your own programs

Keep the `bluetooth.start…Service()` lines and the "No Pairing Required"
setting. Do not use the Radio extension. Your program may use the display
freely while it is not connected; once connected, Home Assistant may write to
it.
