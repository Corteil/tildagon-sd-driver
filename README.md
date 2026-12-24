# SD driver for the Tildagon SD hexpansions

One codebase for two boards:

| Build | Board | EEPROM app |
|---|---|---|
| `single` | [Nathan Dumont's SD Hexpansion](https://github.com/hairymnstr/sdhexpansion) | about 4,200 bytes |
| `dual` | [Dan Nixon's Dual SD Hexpansion](https://github.com/DanNixon/microsd-hexpansion) | about 3,600 bytes, compressed |

**Status: untested on a badge.** The computer tests pass, with fake hardware.

## Layout

- `src/core.py`: menu, mount, remove, format, screen
- `src/board_single.py`, `src/board_dual.py`: what differs between the boards
- `tools/build.py`: joins them and compiles `build/<board>/app.mpy`

The EEPROM takes at most 5,560 bytes. A build that is too big is stored as compressed
source, which the badge unpacks with `deflate` and compiles when it loads.

## Holding C

The badge repeats a held button about every 200 ms, so the C press that opens the app could
also choose the first menu line, Remove. C is therefore ignored each time the app comes to
the front, until half a second has passed without one (`PAUSE` in `src/core.py`).

Format works the same way: the first C asks, and the C that erases must be a new press, at
least half a second after the first was let go.

## Build and install

Needs `mpy-cross`, `mpremote` and Linux.

```
tools/build.py
tools/install.sh single 1     # or: dual, with the hexpansion's port number
```

The install script saves the EEPROM's current files to `backups/` first, and puts them
back if the copy fails.

## Tests

```
python3 tests/test_app.py
```

Runs both boards against fake badge modules and a fake SD bus, on the readable source and
on the shortened source. With `micropython` and `mpy-cross` on the path (or set in
`MICROPYTHON` and `MPYCROSS`), it also starts each compiled `app.mpy`. The scripts in
`tests/badge/` run on a real badge.

## Licence and changes

Licensed under the CERN Open Hardware Licence Version 2 - Permissive (see
[LICENSE.txt](LICENSE.txt)).

The app is modelled on Nathan Dumont's SD Hexpansion app. Dan Nixon designed the Dual SD
Hexpansion and wrote its original firmware.

Modified by Brian Corteil, December 2026: one shared core for both boards, a card-first
menu, shorter messages and compressed EEPROM builds.
