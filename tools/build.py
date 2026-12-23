#!/usr/bin/env python3
"""Join src/core.py with each board file and compile it for the hexpansion's EEPROM.

    tools/build.py    needs mpy-cross, or its path in MPYCROSS
Writes build/<board>.py (readable) and build/<board>/app.mpy. A board too big for
the EEPROM is stored as compressed source, unpacked on the badge with deflate.
"""
import io
import os
import re
import subprocess
import sys
import tokenize
import zlib
from string import ascii_letters as LETTERS

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ROOM = 5560  # 11 blocks of 512 B, less the 72 B of links LittleFS keeps in them
# Names used only inside the driver, shortened to save space
NAMES = ("cards_changed", "foregrounded", "cut_power", "start_spi", "mount_all", "spi_card",
         "new_sdmmc", "present", "settle", "drop_sd", "retries", "SDSC_BLOCKS", "SCRATCH",
         "DEFAULTS", "entries", "leave", "wake", "armed", "SD_FREQ", "APPDIR", "NAMES",
         "notification", "select", "dirty", "sdmmc", "opts", "seen", "msg", "det", "KEYS",
         "CARDS", "TITLE", "SDBase", "setup", "poll", "show", "pending", "power", "card")


def read(name):
    with open(os.path.join(HERE, name)) as f:
        return f.read()


def shorten(text):
    # only code is renamed: strings and comments are left as they are
    token = re.compile(r'(b?"(?:\\.|[^"\\\n])*"|#[^\n]*)')
    parts = token.split(text)
    for i in range(0, len(parts), 2):
        for j, name in enumerate(NAMES):
            parts[i] = re.sub(r"\b%s\b" % name, "q" + LETTERS[j], parts[i])
    return "".join(parts)


def minify(src):
    # drop comments, docstrings and blank lines; indent by one space a level
    lines = src.split("\n")
    drop = set()
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        if t.type == tokenize.COMMENT:
            row, col = t.start
            lines[row - 1] = lines[row - 1][:col].rstrip()
        elif t.type == tokenize.STRING and t.line.strip().startswith(('"""', "'''")):
            drop.update(range(t.start[0], t.end[0] + 1))
    out = []
    for i, line in enumerate(lines, 1):
        text = line.lstrip(" ")
        if text and i not in drop:
            out.append(" " * ((len(line) - len(text)) // 4) + text)
    text = "\n".join(out) + "\n"
    compile(text, "app.py", "exec")
    return text


def compile_mpy(out, text):
    with open(out + "/app.py", "w") as f:
        f.write(text)
    subprocess.check_call([os.environ.get("MPYCROSS", "mpy-cross"), "-O3", "-s", "app.py",
                           out + "/app.py", "-o", out + "/app.mpy"])
    return os.path.getsize(out + "/app.mpy")


def main():
    failed = False
    for board in ("single", "dual"):
        src = read("src/core.py") + "\n\n" + read("src/board_%s.py" % board)
        if re.search(r"\bq[a-zA-Z]\b", src):
            sys.exit("the source already uses a name like qa")
        out = os.path.join(HERE, "build", board)
        os.makedirs(out, exist_ok=True)
        with open(out + ".py", "w") as f:
            f.write(src)
        size = compile_mpy(out, shorten(src))
        how = ""
        if size > ROOM:
            data = zlib.compress(minify(shorten(src)).encode(), 9)
            size = compile_mpy(out, "import io, deflate\nexec(deflate.DeflateIO("
                               "io.BytesIO(%r), deflate.ZLIB).read(), globals())\n" % data)
            how = " (compressed)"
        print("%s: %d of %d bytes%s" % (board, size, ROOM, how))
        failed |= size > ROOM
    if failed:
        sys.exit("too big for the EEPROM")


if __name__ == "__main__":
    main()
