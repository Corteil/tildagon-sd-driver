#!/usr/bin/env python3
"""Computer tests for both boards, on the readable source and on the shortened source
that goes on the EEPROM.

    python3 tests/test_app.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import build  # noqa: E402


def source(board, built):
    src = build.read("src/core.py") + "\n\n" + build.read("src/board_%s.py" % board)
    return build.minify(build.shorten(src)) if built else src


def run(board, built, folder):
    sys.path.insert(0, folder)
    import cases
    try:
        cases.load(source(board, built))
        getattr(cases, board)()
    except Exception:
        traceback.print_exc()
        cases.check("stopped by an error", False)
    bad = [n for n, ok in cases.results if not ok]
    print("%s, %s: %d/%d passed" % (board, "shortened" if built else "readable",
                                     len(cases.results) - len(bad), len(cases.results)))
    return bool(bad)


def start_built(tmp):
    """Start each compiled app.mpy under MicroPython, if it and mpy-cross are here."""
    upy = os.environ.get("MICROPYTHON") or shutil.which("micropython")
    if not upy or not (os.environ.get("MPYCROSS") or shutil.which("mpy-cross")):
        print("compiled builds: skipped (needs micropython and mpy-cross)")
        return 0
    if subprocess.call([sys.executable, os.path.join(HERE, "..", "tools", "build.py")]):
        return 1
    failed = 0
    for board in ("single", "dual"):
        shutil.copy(os.path.join(HERE, "..", "build", board, "app.mpy"),
                    os.path.join(tmp, "driver.mpy"))
        print("%s, compiled:" % board, end=" ", flush=True)
        failed |= subprocess.call([upy, os.path.join(HERE, "mpy_start.py"), tmp])
    return failed


def main():
    if len(sys.argv) > 1:
        return run(sys.argv[1], sys.argv[2] == "1", sys.argv[3])
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        # the tests use the driver's private names, so they are shortened the same way
        shutil.copy(os.path.join(HERE, "fakes.py"), tmp)
        with open(os.path.join(tmp, "cases.py"), "w") as f:
            f.write(build.shorten(build.read("tests/cases.py")))
        for board in ("single", "dual"):
            for built in ("0", "1"):
                folder = tmp if built == "1" else HERE
                failed |= subprocess.call([sys.executable, "-B", __file__, board, built, folder])
        failed |= start_built(tmp)
    return failed


if __name__ == "__main__":
    sys.exit(main())
