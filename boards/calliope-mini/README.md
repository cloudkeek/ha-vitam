# vitam-basis – Calliope mini 3 program for Home Assistant

The ready-made file is **`vitam-basis.hex`**. Connect the Calliope mini 3 via USB,
drag `vitam-basis.hex` onto the `MINI` drive, wait until the yellow LED stops
blinking – done. Home Assistant will then discover the Calliope via Bluetooth.

## What the display shows

| Display | Meaning |
|---|---|
| ♥ (1 s) | program started |
| ☹ | not connected to Home Assistant |
| ✓ (0.5 s) | connected – the display now belongs to Home Assistant |

## Building it yourself (MakeCode)

1. Open <https://makecode.calliope.cc>, new project, hardware **Calliope mini 3**.
2. *Extensions* → add **bluetooth** (MakeCode asks to remove **radio** – confirm;
   both cannot be used at the same time).
3. Switch to the JavaScript view and paste `main.ts`.
4. In the *Explorer* open `pxt.json` and add the Bluetooth config from the
   `pxt.json` in this folder (the `"yotta"` block). Without it the Calliope
   requires pairing and stays invisible to Home Assistant – Calliope MakeCode
   has no "No Pairing Required" switch.
5. *Download* → `.hex` file.

## Using it in your own programs

Keep the `bluetooth.start…Service()` lines and the `"yotta"` block. Do not use
the Radio extension. Your program may use the display freely while it is not
connected; once connected, Home Assistant may write to it.
