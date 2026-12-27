# SD driver for the Tildagon SD hexpansions

One codebase for two boards:

| Build | Board | EEPROM app |
|---|---|---|
| `single` | [Nathan Dumont's SD Hexpansion](https://github.com/hairymnstr/sdhexpansion) | about 4,200 bytes |
| `dual` | [Dan Nixon's Dual SD Hexpansion](https://github.com/DanNixon/microsd-hexpansion) | about 3,600 bytes, compressed |

**Status:** both boards were tested on badges on 25 December 2026: the menu, a held C, both modes
and `tests/badge/write_test.py`. `single` was on a badge with custom firmware. `dual` was on one with
standard firmware, and also passed `raw_test.py` and `two_card_test.py` with two cards in.
On 27 December 2026 four cards worked at once on one badge: two in one `dual`, one in another
`dual` and one in a `single`. Two `dual` boards with two cards each can't run together, as both
need the SPI bus.

## Layout

- `src/core.py`: menu, mount, remove, format, screen
- `src/board_single.py`, `src/board_dual.py`: what differs between the boards
- `tools/build.py`: joins them and compiles `build/<board>/app.mpy`

The EEPROM takes at most 5,560 bytes. A build that is too big is stored as compressed
source, which the badge unpacks with `deflate` and compiles when it loads.

## Names of the cards

| Board | Mounted at | In port 6 |
|---|---|---|
| `single` | `/sdcard_<port>` | `/sdcard_6` |
| `dual` | `/sdcard_<port>_<card>`, even with one card in | `/sdcard_6_1`, `/sdcard_6_2` |

A name depends only on where the card is. For apps that only know the names the boards' first
drivers used, change **Names: Port** to **Names: Stock** in the menu: `/sdcard` on `single`,
`/sdcard_1` and `/sdcard_2` on `dual`. A stock name that another board already has is not used
twice: that card gets its port name. Apps should look for any mount that starts with `/sdcard`.

## Holding C

The badge repeats a held button, usually every 200 to 300 ms but later when it is busy. So after
any C, the driver ignores further ones until the badge reports that C was let go. Before that, a
held C erased a card.

The C press that opens the app could also choose the first menu line, Remove. C is therefore
ignored each time the app comes to the front, until half a second has passed without one
(`PAUSE` in `src/core.py`).

Format asks first, and the C that erases must be a new press, at least half a second after the
first.

## From SPI back to SD 1-bit

A card that has been in SPI mode stays in it until it loses power. On the `single` board the
pull-ups on the signal lines keep an idle card alive with its power switched off, so the driver
holds those lines low while the power is off.

## Build and install

Needs `mpy-cross`, `mpremote` and Linux.

```
tools/build.py
tools/install.sh single 1     # or: dual, with the hexpansion's port number
```

Nathan Dumont's board only takes the new driver while its WP pins are shorted.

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
