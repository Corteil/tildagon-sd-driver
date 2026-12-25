"""Fake badge modules and a fake SD bus for the computer tests.

The fake bus copies what was seen on the real Dual SD board (2026-11-30):
- the first read after switching cards returns wrong data (old card still on MISO);
- a command to the other card while one is still busy after a write hangs it;
- both CS lines low at once (outside the CMD0 wake) is an error;
- the driver bound-checks block numbers against the last card it set up;
- a card that has been in SPI mode can't go to SD mode until its power goes.
"""
import asyncio
import os
import sys
import time
import types


class Bus:
    def __init__(self):
        self.reset()

    def reset(self):
        self.slots = {1: None, 2: None}  # slot -> HWCard
        self.hs1_mode, self.cs2 = "in", 1
        self.last_card = None
        self.switch_dirty = False
        self.errors = []
        self.spi_owner = None
        self.mmc_host = False  # one SD/MMC host for both slots: any deinit stops it
        sys.modules.pop("_sdmmc", None)
        self.drop_ls5 = 0
        self.cuts = 0
        self.lines = {}  # gpio -> Pin
        self.off = False

    def all_low(self):
        # The lines' pull-ups keep an idle card alive with its power switch off (seen on the
        # SD Hexpansion, 2026-12-25), unless they are held low.
        return all(p.mode == "out" and p.val == 0 for p in self.lines.values())

    def unpower(self):
        for hw in self.slots.values():
            if hw:
                hw.mode, hw.hung = None, False

    def cs_low(self):
        out = []
        if self.hs1_mode == "out":
            out.append(1)
        if self.cs2 == 0:
            out.append(2)
        return [n for n in out if self.slots[n]]


BUS = Bus()


class HWCard:
    def __init__(self, blocks):
        self.blocks = blocks
        self.data = {}
        self.mode = None  # None (fresh), "SD" or "SPI"
        self.busy = False
        self.hung = False
        self.no_sd = False  # never starts in SD mode


class Pin:
    IN, OUT, PULL_UP = "in", "out", "pu"

    def __init__(self, gpio):
        self.gpio = gpio
        self.mode, self.val = "in", 1
        BUS.lines[gpio] = self

    def init(self, mode=None, pull=None, value=None):
        if BUS.off and mode == "in" and self.mode == "out" and BUS.all_low():
            BUS.unpower()
        self.mode = mode
        if value is not None:
            self.val = value
        if self.gpio == 39:
            BUS.hs1_mode = mode

    def value(self, v=None):
        if v is None:
            return self.val
        self.val = v


class EPin:
    """An expander pin. LS_A is card detect 1 or the SD board's power switch."""
    IN, OUT = "in", "out"

    def __init__(self, name):
        self.name, self.mode, self.val = name, "in", 1

    def init(self, mode, value=None):
        self.mode = mode
        if value is not None:
            self.value(value)

    def on(self):
        self.val = 1
        BUS.off = False

    def off(self):
        self.val = 0
        BUS.off = True  # not enough by itself: see all_low()

    def value(self, v=None):
        if v is None:
            if self.mode == "in" and self.name == "LS_A":
                return 0 if BUS.slots[1] else 1
            if self.mode == "in" and self.name == "LS_D":
                return 0 if BUS.slots[2] else 1
            if self.name == "LS_E":
                return BUS.cs2
            return self.val
        if self.name == "LS_E":
            if BUS.drop_ls5:  # an I2C write that silently didn't happen
                BUS.drop_ls5 -= 1
                return
            BUS.cs2 = v
        self.val = v


class DetectPin:  # a port's detect line: driven high, it cuts the port's power
    IN, OUT, IRQ_RISING, IRQ_FALLING = "in", "out", 1, 2

    def __init__(self):
        self.irqs = {1: "removed", 2: "inserted"}

    def irq(self, handler=None, trigger=3):
        for t in (1, 2):
            if trigger & t:
                self.irqs[t] = handler

    def init(self, mode, value=None):
        if mode == "out":
            assert value == 1 and BUS.spi_owner is None
            if any(self.irqs.values()):
                BUS.errors.append("the hexpansion manager saw the power cut")
            BUS.cuts += 1
            BUS.unpower()

    def value(self):
        return 0


class SDCard:
    def __init__(self, slot, width=1, sck=None, mosi=None, miso=None, cs=None, cmd=None,
                 data=None, freq=None):
        self.slot = slot
        if slot == 3:
            if BUS.spi_owner:
                raise OSError(-259, "ESP_ERR_INVALID_STATE")
            BUS.spi_owner = self
            cs.init(Pin.OUT, value=1)  # the IDF driver claims its CS pin
        else:
            BUS.mmc_host = True
        self.hw = None  # in SD mode: the one card; in SPI: the last card set up

    def _target(self):
        here = [n for n in (1, 2) if BUS.slots[n]]
        if not here:
            raise OSError(116)
        if self.slot != 3:
            if not BUS.mmc_host:
                BUS.errors.append("SD/MMC host was stopped")
                raise OSError(116)
            assert len(here) == 1, "SD mode with two cards"
            return BUS.slots[here[0]]
        sel = BUS.cs_low()
        if len(sel) != 1:
            BUS.errors.append("selected %s" % sel)
            raise OSError(5)
        n = sel[0]
        hw = BUS.slots[n]
        other = BUS.slots[3 - n]
        if other and other.busy:
            other.hung = True
            BUS.errors.append("card %d still busy when card %d used" % (3 - n, n))
            raise OSError(5)
        if hw.hung:
            raise OSError(116)
        if BUS.last_card != n:
            BUS.switch_dirty = True
        BUS.last_card = n
        return hw

    def info(self):
        hw = self._target()
        if self.slot == 3:
            hw.mode = "SPI"
        else:
            if hw.mode == "SPI" or hw.no_sd:
                raise OSError(116, "card stuck in SPI mode")
            hw.mode = "SD"
        self.hw = hw
        BUS.switch_dirty = False
        return (hw.blocks * 512, 512)

    def readblocks(self, b, buf):
        if self.hw is None:  # the real driver sets the card up on first use
            self.info()
        hw = self._target()
        if b + len(buf) // 512 > self.hw.blocks:
            raise OSError(22, "out of range for the last card set up")
        hw.busy = False
        wrong, BUS.switch_dirty = BUS.switch_dirty, False
        for i in range(len(buf) // 512):
            buf[i * 512:(i + 1) * 512] = b"\xee" * 512 if wrong else hw.data.get(b + i, bytes(512))

    def writeblocks(self, b, buf):
        hw = self._target()
        if BUS.switch_dirty:
            BUS.errors.append("write straight after a switch")
        for i in range(len(buf) // 512):
            hw.data[b + i] = bytes(buf[i * 512:(i + 1) * 512])
        hw.busy = True

    def ioctl(self, op, arg):
        return 0

    def deinit(self):
        if self.slot == 3:
            BUS.spi_owner = None
        else:
            BUS.mmc_host = False


class Note(str):
    def update(self, delta):
        pass

    def draw(self, ctx):
        pass


class Clock:
    ms = 0

    def sleep(self, ms):
        self.ms += ms


CLOCK = Clock()
EVENTS = []
HANDLERS = {}  # app: what it does when a button is let go
SETTINGS = {}


def mod(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


def install():
    mod("machine", Pin=Pin, SDCard=SDCard)
    mod("settings", get=lambda k, d=None: SETTINGS.get(k, d), set=SETTINGS.__setitem__,
        save=lambda: None)
    v = mod("vfs", mounts={})

    def mount(dev, path):
        assert path not in v.mounts
        b = bytearray(512)
        dev.readblocks(0, b)
        assert bytes(b) != b"\xee" * 512, "mount read wrong data"
        v.mounts[path] = dev

    def umount(path):
        v.mounts.pop(path).ioctl(3, 0)

    class VfsFat:
        @staticmethod
        def mkfs(dev):
            dev.writeblocks(0, bytearray(b"\x55" * 512))
    v.mount, v.umount, v.VfsFat = mount, umount, VfsFat

    real_listdir = os.listdir
    mod("os_fake", listdir=lambda p="/": [k[1:] for k in v.mounts] if p == "/" else real_listdir(p),
        statvfs=lambda p: (32768, 32768, 485000, 467000))

    class App:
        def __init__(self):
            pass

        def minimise(self):
            EVENTS.append("minimised")
    mod("app", App=App)

    class Cfg:
        def __init__(self, port):
            self.port = port
            self.pin = [Pin(g) for g in (39, 40, 41, 42)]
            self.ls_pin = [EPin("LS_" + c) for c in "ABCDE"]

    class Ev:
        def __init__(self, *a):
            self.a = a
    system = mod("system")
    hexp = mod("system.hexpansion")
    mod("system.hexpansion.config", HexpansionConfig=Cfg)
    hexp.app = mod("system.hexpansion.app", Hexpansion_inserted="inserted",
                   Hexpansion_removed="removed",
                   HexpansionManagerApp=types.SimpleNamespace(
                       hexpansion_pins=[DetectPin() for _ in range(6)]))
    system.hexpansion = hexp
    time.sleep_ms = CLOCK.sleep
    time.ticks_ms = lambda: CLOCK.ms
    time.ticks_diff = lambda a, b: a - b
    HANDLERS.clear()
    mod("system.eventbus", eventbus=types.SimpleNamespace(
        emit=EVENTS.append, on=lambda kind, handler, app: HANDLERS.__setitem__(app, handler)))
    mod("events")
    mod("events.input", BUTTON_TYPES={"CONFIRM": "confirm"}, ButtonUpEvent=Ev)
    mod("system.hexpansion.events", HexpansionAppLauncherAddEvent=Ev)
    mod("system.launcher")
    mod("system.launcher.app", AppDirAddedNotificationEvent=Ev,
        AppDirRemovedNotificationEvent=Ev)
    mod("system.scheduler")
    mod("system.scheduler.events", RequestForegroundPushEvent=Ev)

    class Menu:
        def __init__(self, app, items, select_handler=None, back_handler=None):
            self.menu_items, self.back_handler, self.position = items, back_handler, 0

        def draw(self, ctx):
            pass

        def update(self, delta):
            pass
    mod("app_components", Menu=Menu, Notification=Note, clear_background=lambda c: None)

    async def sleep_ms(ms):
        await asyncio.sleep(0)
    asyncio.sleep_ms = sleep_ms  # MicroPython has it. async_helpers has not, in standard firmware
    return v
