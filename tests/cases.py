"""The driver tests. Run through test_app.py, which picks the board and the build."""
import asyncio
import sys
import types

from fakes import BUS, CLOCK, EVENTS, HANDLERS, SETTINGS, HWCard, install

VFS = install()
NS = {}
results = []
GB = 2 * 1024 * 1024  # blocks per GB


def load(src):
    exec(compile(src.replace("import os\n", "import os_fake as os\n"), "app.py", "exec"), NS)


def check(name, cond):
    results.append((name, bool(cond)))
    if not cond:
        print("FAIL " + name)


def fresh(c1=None, c2=None, fast=None, auto=None, quiet=None):
    BUS.reset()
    VFS.mounts.clear()
    SETTINGS.clear()
    del EVENTS[:]
    keys = NS["__app_export__"].KEYS
    for key, value in zip(keys, (auto, quiet, fast)):
        if value is not None:
            SETTINGS[key] = value
    BUS.slots[1], BUS.slots[2] = c1, c2
    return NS["__app_export__"](sys.modules["system.hexpansion.config"].HexpansionConfig(1))


def frames(a, ms):
    for _ in range(ms // 50):
        CLOCK.sleep(50)
        a.update(50)


def let_go(a, button="confirm"):
    HANDLERS[a](types.SimpleNamespace(button=[button]))


def press(a, label):
    let_go(a)
    frames(a, 600)  # past the pause after opening
    press_now(a, label)


def press_now(a, label):
    a.select_handler(label, a.menu.menu_items.index(label))


def tick(a):
    # what the badge does between key presses
    if len(a.CARDS) > 1:
        now = [None, a.present(1), a.present(2)]
        if now != a.seen:
            a.cards_changed(now)
    a.update(10)


class Ctx(list):
    def move_to(self, x, y):
        return self

    def rgb(self, *a):
        return self
    rectangle = rgb

    def save(self):
        pass
    restore = clip = save

    def text(self, t):
        self.append(t)


def drawn(a):
    a.notification, c = None, Ctx()
    a.draw(c)
    return list(c)


def rw(dev, blk, payload):
    dev.writeblocks(blk, bytearray(payload * 512))


def rd(dev, blk):
    b = bytearray(512)
    dev.readblocks(blk, b)
    return bytes(b)


def pause(a, first):
    # C is ignored for half a second each time the app comes to the front
    a.update(10)
    CLOCK.sleep(50)
    before = list(a.menu.menu_items)
    press_now(a, first)
    check("C ignored just after starting", a.menu.menu_items == before)
    frames(a, 600)
    CLOCK.sleep(5000)  # in the background: no updates
    press_now(a, first)
    check("C ignored before the first update back in front", a.menu.menu_items == before)
    for _ in range(10):  # C held for 2 s: the firmware repeats it every 200 ms
        frames(a, 200)
        press_now(a, first)
    check("C held while opening is ignored", a.menu.menu_items == before)
    for _ in range(3):  # and when a busy badge repeats it late
        frames(a, 900)
        press_now(a, first)
    check("C held while opening, repeated late, is ignored", a.menu.menu_items == before)
    let_go(a)
    frames(a, 600)
    press_now(a, first)
    check("C works 0.6 s after letting go", a.menu.menu_items != before)


def held_format(a, label, slot):
    # holding C on Format only asks; letting go and pressing again erases
    press(a, label)
    for _ in range(15):  # held for 3 s
        frames(a, 200)
        press_now(a, label)
    check("C held on Format does not erase", 0 not in BUS.slots[slot].data
          and a.notification.startswith("Confirm ERASE"))
    for _ in range(5):  # a busy badge can repeat it later than the pause
        frames(a, 900)
        press_now(a, label)
    let_go(a, "cancel")
    frames(a, 900)
    press_now(a, label)
    check("C held on Format, repeated late, does not erase", 0 not in BUS.slots[slot].data)
    let_go(a)
    press_now(a, label)
    check("a C that bounces as it is let go does not erase", 0 not in BUS.slots[slot].data)
    let_go(a)
    frames(a, 600)
    press_now(a, label)
    check("C let go and pressed again erases", BUS.slots[slot].data.get(0) == b"\x55" * 512)


def single():
    a = fresh(HWCard(8 * GB))
    held_format(a, "Format", 1)

    a = fresh(HWCard(8 * GB), auto=True)
    tick(a)
    pause(a, "Remove")
    check("then Remove removes", not a.mounts)
    a = fresh(HWCard(8 * GB))
    press(a, "Format")
    CLOCK.sleep(5000)
    press_now(a, "Format")
    check("an ignored C does not format", 0 not in BUS.slots[1].data)

    a = fresh(HWCard(16 * GB))
    tick(a)
    check("menu", a.menu.menu_items == ["Mount", "Format", "Auto: Off", "Quiet: Off", "Mode: SPI",
                                             "Names: Port"])
    check("auto mount off by default", not a.mounts)
    press(a, "Mount")
    check("mount over SPI", a.mounts == {1: "/sdcard_1"} and a.mode == "SPI"
          and a.notification == "/sdcard_1 (SPI)")
    check("menu offers Remove", a.menu.menu_items[0] == "Remove")
    check("size drawn when mounted", drawn(a) == ["1: 15.9 GB, 15.3 free"])
    press(a, "Remove")
    check("remove frees the bus", not a.mounts and a.sd is None and BUS.spi_owner is None
          and a.notification == "Card OK to remove")
    check("nothing drawn after remove", drawn(a) == [])

    a = fresh(HWCard(8 * GB), auto=True)
    tick(a)
    check("auto mount", a.mounts == {1: "/sdcard_1"} and a.menu.menu_items[0] == "Remove")

    a = fresh(HWCard(8 * GB), fast=True)
    press(a, "Mount")
    check("SD 1-bit", a.mode == "SD 1-bit" and BUS.spi_owner is None and a.sd_slot == 1)

    a = fresh(HWCard(8 * GB), fast=True)
    BUS.slots[1].no_sd = True
    press(a, "Mount")
    check("falls back to SPI", a.mode == "SPI" and a.mounts and a.sd_slot is None)

    a = fresh(HWCard(8 * GB))
    press(a, "Mount")
    press(a, "Mode: SPI")
    check("mode change moves a mounted card", a.mode == "SD 1-bit" and a.mounts
          and a.notification == "Mode: SD 1-bit" and SETTINGS["sdhexp_sdmode"] is True)

    a = fresh()
    press(a, "Mount")
    check("no card: message, nothing held", not a.mounts and a.sd is None
          and "no card?" in a.notification and BUS.spi_owner is None)

    a = fresh(HWCard(8 * GB))
    BUS.spi_owner = object()
    press(a, "Mount")
    check("SPI busy: says so", "SPI in use" in a.notification and not a.mounts)

    a = fresh(auto=True)
    tick(a)
    check("auto mount with no card: message", not a.mounts
          and str(a.notification).startswith("Mount failed"))

    a = fresh(HWCard(8 * GB))
    press(a, "Format")
    check("first Format only asks", 0 not in BUS.slots[1].data
          and a.notification == "Confirm ERASE")
    a.menu.back_handler()
    press(a, "Format")
    check("leaving cancels the first press", 0 not in BUS.slots[1].data)
    press(a, "Format")
    check("second press formats, stays unmounted", BUS.slots[1].data[0] == b"\x55" * 512
          and not a.mounts and a.sd is None and a.notification == "Formatted")

    a = fresh(HWCard(8 * GB), auto=True)
    tick(a)
    for mode, was in (("SPI", "Mode: SPI"), ("SD 1-bit", "Mode: SD 1-bit")) * 2:
        press(a, was)
        check("mode changes from " + mode, a.mounts and a.mode != mode)

    a = fresh(HWCard(8 * GB))
    press(a, "Mount")
    press(a, "Format")
    press(a, "Format")
    check("format mounts again", a.mounts and BUS.slots[1].data[0] == b"\x55" * 512)
    a.deinit()
    a.deinit()
    check("deinit lets go", not a.mounts and a.sd is None and not VFS.mounts
          and BUS.spi_owner is None)

    # stock names
    a = fresh(HWCard(8 * GB))
    a.config.port = 5
    press(a, "Mount")
    check("port name", a.mounts == {1: "/sdcard_5"})
    press(a, "Names: Port")
    check("stock name, changed while mounted", a.mounts == {1: "/sdcard"} and "/sdcard" in VFS.mounts
          and len(VFS.mounts) == 1 and SETTINGS["sdhexp_stock"] is True
          and a.menu.menu_items[-1] == "Names: Stock")
    press(a, "Remove")
    VFS.mounts["/sdcard"] = None  # another board has it
    press(a, "Mount")
    check("stock name taken: port name", a.mounts == {1: "/sdcard_5"})


def dual():
    a = fresh(HWCard(8 * GB), HWCard(8 * GB))
    tick(a)
    press(a, "Card 2")
    held_format(a, "Format 2", 2)
    check("the other card is untouched", 0 not in BUS.slots[1].data)

    a = fresh(HWCard(8 * GB))
    tick(a)
    pause(a, "Card 1")
    press_now(a, "Remove 1")
    check("C held on Card does not remove", a.mounts)
    press(a, "Remove 1")
    check("then Remove removes", not a.mounts)

    a = fresh(HWCard(16 * GB))
    tick(a)
    check("pick menu", a.menu.menu_items
          == ["Card 1", "Card 2", "Auto: On", "Quiet: Off", "Mode: SD 1-bit",
              "Names: Port"])
    check("one card: SD 1-bit, SPI free", a.mounts == {1: "/sdcard_1_1"} and a.mode == "SD 1-bit"
          and BUS.spi_owner is None)
    press(a, "Card 1")
    check("card menu", a.menu.menu_items == ["Remove 1", "Format 1"])
    a.menu.back_handler()
    check("back to the pick menu", a.menu.menu_items[0] == "Card 1" and a.menu.position == 0
          and "minimised" not in EVENTS)
    a.menu.back_handler()
    check("back again leaves", "minimised" in EVENTS)
    press(a, "Card 2")
    check("empty slot", a.menu.menu_items == ["Empty 2", "Format 2"])
    press(a, "Format 2")
    check("format an empty slot: no card", a.notification == "No card 2")

    a = fresh(HWCard(8 * GB), HWCard(32 * GB))
    tick(a)
    check("two cards in SPI", a.mounts == {1: "/sdcard_1_1", 2: "/sdcard_1_2"} and a.mode == "SPI")
    d1, d2 = VFS.mounts["/sdcard_1_1"], VFS.mounts["/sdcard_1_2"]
    ok = True
    for i in range(50):
        rw(d1, 100 + i, b"A")
        rw(d2, 100 + i, b"B")
        ok &= rd(d1, 100 + i) == b"A" * 512 and rd(d2, 100 + i) == b"B" * 512
    check("interleaved reads and writes", ok and not BUS.errors)
    check("sizes drawn", drawn(a) == ["1: 15.9 GB, 15.3 free", "2: 15.9 GB, 15.3 free"])

    a = fresh(HWCard(32 * GB), HWCard(8 * GB))
    tick(a)
    rd(VFS.mounts["/sdcard_1_1"], 30 * GB)
    check("high block on the bigger card", not BUS.errors)

    a = fresh(HWCard(8 * GB), HWCard(16 * GB))
    tick(a)
    rw(VFS.mounts["/sdcard_1_2"], 5, b"C")
    BUS.slots[2] = None
    tick(a)
    check("card pulled mid-write", a.mounts == {1: "/sdcard_1_1"}
          and rd(VFS.mounts["/sdcard_1_1"], 7) == bytes(512) and not BUS.errors)

    a = fresh(HWCard(16 * GB))
    tick(a)
    BUS.slots[2] = HWCard(8 * GB)
    tick(a)
    check("second card in: both over SPI", a.mode == "SPI"
          and a.mounts == {1: "/sdcard_1_1", 2: "/sdcard_1_2"} and set(VFS.mounts) == set(a.mounts.values())
          and not BUS.errors)
    BUS.slots[2] = None
    tick(a)
    press(a, "Card 1")
    press(a, "Remove 1")
    press(a, "Mount 1")
    check("Remove + Mount goes back to SD 1-bit", a.mode == "SD 1-bit" and BUS.cuts
          and not BUS.errors)
    pins = sys.modules["system.hexpansion.app"].HexpansionManagerApp.hexpansion_pins
    check("plug detect restored after the power cut",
          all(p.irqs == {1: "removed", 2: "inserted"} for p in pins))

    a = fresh(HWCard(8 * GB), HWCard(8 * GB))
    tick(a)
    press(a, "Card 2")
    press(a, "Format 2")
    check("first Format only asks", 0 not in BUS.slots[2].data
          and a.notification == "Confirm ERASE 2")
    a.menu.back_handler()
    press(a, "Card 2")
    press(a, "Format 2")
    check("leaving cancels the first press", 0 not in BUS.slots[2].data)
    press(a, "Format 2")
    check("formats its own card only", BUS.slots[2].data.get(0) == b"\x55" * 512
          and 0 not in BUS.slots[1].data and 2 in a.mounts and not BUS.errors)

    a = fresh(HWCard(8 * GB), HWCard(8 * GB))
    BUS.spi_owner = object()
    tick(a)
    check("SPI busy: message", not a.mounts and str(a.notification).startswith("Mount failed"))

    a = fresh(HWCard(8 * GB), auto=False)
    tick(a)
    check("auto off: not mounted", not a.mounts)
    press(a, "Card 1")
    press(a, "Mount 1")
    check("mount from the menu", a.mounts == {1: "/sdcard_1_1"})

    a = fresh(HWCard(GB), HWCard(16 * GB))
    tick(a)
    check("2 GB + 16 GB: big one only", a.mounts == {2: "/sdcard_1_2"}
          and a.notification == "Card 1: use alone")

    a = fresh(HWCard(8 * GB))
    BUS.slots[1].mode = "SPI"
    tick(a)
    check("card left in SPI by a reset", a.mode == "SD 1-bit" and a.mounts)

    a = fresh(HWCard(8 * GB))
    BUS.slots[1].no_sd = True
    tick(a)
    check("card with no SD mode: SPI", a.mode == "SPI" and a.mounts)

    a = fresh(HWCard(8 * GB))
    reg = sys.modules.setdefault("_sdmmc", {"used": {}, "keep": []})
    reg["used"][1] = object()
    BUS.mmc_host = True
    tick(a)
    check("SD/MMC slot 1 taken: use 0", a.mode == "SD 1-bit" and a.sd_slot == 0)
    press(a, "Card 1")
    press(a, "Remove 1")
    check("remove keeps the host for the other board", BUS.mmc_host and 0 not in reg["used"])

    a = fresh(HWCard(8 * GB), HWCard(16 * GB))
    tick(a)
    d1, d2 = VFS.mounts["/sdcard_1_1"], VFS.mounts["/sdcard_1_2"]
    ok = True
    for i in range(20):
        BUS.drop_ls5 = 1
        rw(d2, 300 + i, b"D")
        BUS.drop_ls5 = 1
        ok &= rd(d1, 300 + i) == bytes(512) and rd(d2, 300 + i) == b"D" * 512
    check("lost card 2 CS writes retried", ok and not BUS.errors and a.retries > 0)

    a = fresh(HWCard(8 * GB), HWCard(16 * GB))
    tick(a)
    press(a, "Mode: SD 1-bit")
    check("mode change with two cards", a.mode == "SPI" and set(a.mounts) == {1, 2}
          and SETTINGS["dualsd_fast"] is False and not BUS.errors)
    a.deinit()
    a.deinit()
    check("deinit lets go", not a.mounts and a.sd is None and not VFS.mounts
          and BUS.spi_owner is None)

    # the background task notices a card without any help
    a = fresh()

    async def run():
        task = asyncio.ensure_future(a.background_task())
        for _ in range(5):
            await asyncio.sleep(0)
        BUS.slots[1] = HWCard(8 * GB)
        for _ in range(20):
            await asyncio.sleep(0)
        task.cancel()
    asyncio.run(run())
    check("card detect in the background", a.mounts == {1: "/sdcard_1_1"})

    # names say the port and the card
    a = fresh(None, HWCard(8 * GB))
    a.config.port = 6
    tick(a)
    check("one card, in slot 2 of port 6", a.mounts == {2: "/sdcard_6_2"})
    a = fresh(HWCard(8 * GB), HWCard(8 * GB))
    a.config.port = 6
    tick(a)
    check("two cards in port 6", a.mounts == {1: "/sdcard_6_1", 2: "/sdcard_6_2"})
    press(a, "Names: Port")
    check("stock names, both cards", a.mounts == {1: "/sdcard_1", 2: "/sdcard_2"}
          and set(VFS.mounts) == {"/sdcard_1", "/sdcard_2"} and not BUS.errors)
    press(a, "Names: Stock")
    check("and back", a.mounts == {1: "/sdcard_6_1", 2: "/sdcard_6_2"})
