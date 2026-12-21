# Boards

Each folder holds the companion program for one board: the MakeCode source
(`main.ts`, `pxt.json`), a README and, once tested, the ready-made
`vitam-basis.hex`.

| Folder | Board | Status |
|---|---|---|
| [`calliope-mini/`](calliope-mini/) | Calliope mini 3 | tested |
| [`microbit/`](microbit/) | BBC micro:bit (V2 recommended) | tested on V2.21, `.hex` follows |

All boards use the same Bluetooth profile. The integration tells them apart by
their Bluetooth name; see `custom_components/vitam/boards.py`.
