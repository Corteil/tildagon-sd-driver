# Handover: SD hexpansion driver (23 December 2026)

One codebase for Nathan Dumont's SD Hexpansion (`single`) and Dan Nixon's Dual SD
Hexpansion (`dual`). See the [README](README.md) for layout, build and install.

## State

- Computer tests pass with fake hardware. **Never run on a badge.**
- Intended to replace the drivers in [sdhexpansion](https://github.com/Corteil/sdhexpansion)
  and [tildagon-dual-sd](https://github.com/Corteil/tildagon-dual-sd). Those stay as they
  are until this one passes on a badge.

## Next

1. At home: `tools/build.py`, `tools/install.sh single <port>` (or `dual`). The script backs
   up the EEPROM first.
2. Run `tests/badge/write_test.py`; on the dual board also `raw_test.py` and
   `two_card_test.py`. Use a spare card for writes (`two_card_test.py FORMAT2` formats card 2).
3. Open the app with a short C and with a long one: the card must stay mounted (the pause
   added on 24 December, only tested on a computer).
   Then hold C on Format, with a spare card in: it must only ask.
4. Check the menu, Remove/Mount, Format, both modes, and the card's apps in the launcher.
5. If it passes: point the two older READMEs and
   [tildagon-apps](https://github.com/Corteil/tildagon-apps) here.

## Take care

- The EEPROM file area limits `app.mpy` to 5,560 bytes; large builds are stored compressed.
- On the dual board `ls_pin[0]` is card detect: never drive it.
- SPI mode and the HDMI mirror both need SPI2; SD 1-bit mode works alongside the mirror.
- Credit: Dan Nixon (dual board and its original firmware), Nathan Dumont (SD Hexpansion
  and its app).
