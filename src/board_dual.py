# Board file: Dan Nixon's Dual SD Hexpansion (https://github.com/DanNixon/microsd-hexpansion).
# Dan designed the board and wrote its original firmware. Licensed under CERN-OHL-P v2.
#
# MOSI HS2, SCK HS3, MISO HS4, CS slot 1 HS1, CS slot 2 LS5, card detect LS1 / LS4
# (0 = card in). No card power switch, so the whole port's power is cut to get a card out
# of SPI mode.
#
# Two cards share one SPI bus (SPI2). The native SDCard driver sets its own CS pin (HS1) by
# software for every command, so card 2 is reached by making HS1 an input (the pull-up keeps
# card 1 off) and pulling LS5 low. A single card can instead use SD 1-bit mode.
import system.hexpansion.app as manager
from machine import Pin
from asyncio import sleep_ms  # not async_helpers: standard firmware has none there

SDSC_BLOCKS = 4194304  # 2 GB: old byte-addressed cards are this size or smaller
SCRATCH = bytearray(512)


class Card:
    # block device for one slot; switches the shared bus to this card on each use
    def __init__(self, drv, n, blocks):
        self.drv, self.n, self.blocks = drv, n, blocks

    def readblocks(self, b, buf):
        self.drv.select(self.n)
        self.drv.sd.readblocks(b, buf)

    def writeblocks(self, b, buf):
        self.drv.select(self.n)
        self.drv.dirty = True
        self.drv.sd.writeblocks(b, buf)

    def ioctl(self, op, arg):
        if op == 4:
            return self.blocks
        if op == 5:
            return 512
        if op == 3 and self.drv.cards.get(self.n) is self:  # sync: let the last write finish
            self.drv.select(self.n)
            self.drv.settle()
        return 0  # init/deinit: the shared driver is started and stopped by the app


class DualSDApp(SDBase):
    CARDS = (1, 2)
    TITLE = "Dual SD"
    KEYS = ("dualsd_auto", "dualsd_quiet", "dualsd_fast", "dualsd_stock")
    DEFAULTS = (True, False, True, False)

    def setup(self):
        c = self.config
        self.det = (c.ls_pin[0], c.ls_pin[3])
        for p in self.det:
            p.init(p.IN)
        c.ls_pin[4].init(c.ls_pin[4].OUT)
        c.ls_pin[4].value(1)
        self.cur = None
        self.dirty = False
        self.retries = 0  # LS5 writes that had to be repeated
        self.seen = [None, None, None]

    # ---- the bus ----
    def present(self, n):
        return self.det[n - 1].value() == 0

    def cs(self, n):
        # select slot n (0 = none); HS1 as an input lets its pull-up hold card 1 off
        # Card 1 off first, then LS5, read back (an expander write can fail without an
        # error, which left card 2 listening to card 1's commands), then card 1 on.
        c = self.config
        c.pin[0].init(Pin.IN, Pin.PULL_UP)
        want = 0 if n == 2 else 1
        for _ in range(5):
            c.ls_pin[4].value(want)
            if c.ls_pin[4].value() == want:
                break
            self.retries += 1
        else:
            raise OSError("card 2 CS stuck")
        if n == 1:
            c.pin[0].init(Pin.OUT, value=1)

    def settle(self):
        # a read waits until the card has finished a write; switching before then hung it
        if self.dirty:
            self.sd.readblocks(0, SCRATCH)
            self.dirty = False

    def select(self, n):
        if self.cur == n or self.mode != "SPI":
            return
        self.settle()
        self.cs(n)
        self.cur = n
        self.sd.readblocks(0, SCRATCH)  # the first read after a switch can be wrong

    def wake(self):
        # CMD0 to both slots with both CS low: every card goes into SPI mode, so none
        # stays in SD mode answering on the shared lines while the other is set up
        c = self.config
        mosi, sck = c.pin[1], c.pin[2]
        mosi.init(Pin.OUT, value=1)
        sck.init(Pin.OUT, value=0)
        c.pin[0].init(Pin.OUT, value=1)
        c.ls_pin[4].value(1)

        def send(data):
            for byte in data:
                for i in range(7, -1, -1):
                    mosi.value((byte >> i) & 1)
                    sck.value(1)
                    sck.value(0)
        send(b"\xff" * 10)
        c.pin[0].value(0)
        c.ls_pin[4].value(0)
        send(b"\x40\x00\x00\x00\x00\x95" + b"\xff" * 16)
        c.pin[0].value(1)
        c.ls_pin[4].value(1)
        send(b"\xff")
        mosi.init(Pin.IN)
        sck.init(Pin.IN)

    def cut_power(self):
        # The port's detect line, low while a hexpansion is in, switches its power: drive
        # it high for a moment. The hexpansion manager watches the same line and would
        # restart this app, so its interrupts are off meanwhile.
        c = self.config
        ls = c.ls_pin[4]
        for p in c.pin:
            p.init(Pin.IN)
        ls.init(ls.IN)
        p = manager.HexpansionManagerApp.hexpansion_pins[c.port - 1]
        p.irq(handler=None)
        try:
            p.init(p.OUT, value=1)
            time.sleep_ms(200)
        finally:
            p.init(p.IN)
        time.sleep_ms(200)
        p.value()  # the expander now has "plugged in" as the last level
        p.irq(handler=manager.Hexpansion_inserted, trigger=p.IRQ_FALLING)
        p.irq(handler=manager.Hexpansion_removed, trigger=p.IRQ_RISING)
        c.pin[0].init(Pin.IN, Pin.PULL_UP)
        ls.init(ls.OUT, value=1)

    def spi_card(self, n):
        c = self.config
        sd = SDCard(slot=3, sck=c.pin[2], mosi=c.pin[1], miso=c.pin[3], cs=c.pin[0])
        self.cs(n)  # after SDCard(): it takes HS1 as its CS pin
        try:
            info = sd.info()
        except:  # noqa: E722 (raised again)
            sd.deinit()
            raise
        return sd, info[0] // info[1]

    def start(self):
        # (re)start the bus for the cards that are in; mounted cards stay mounted
        keep = list(self.mounts)
        self.stop()
        c = self.config
        here = [n for n in (1, 2) if self.present(n)]
        if not here:
            raise OSError("no card")
        if len(here) == 1 and self.opts[2] and len(sdmmc()["used"]) < 2:
            self.cut_power()
            self.new_sdmmc()
            try:
                self.sd.info()
                self.cards[here[0]] = self.sd
                self.mode = "SD 1-bit"
            except Exception:
                self.drop_sd()
        if not self.cards:
            self.start_spi(here)
        for n in keep:
            if n in self.cards:
                self.mount(n)

    def start_spi(self, here):
        self.wake()
        size = {}
        for n in here:
            sd, size[n] = self.spi_card(n)
            sd.deinit()
        if len(here) == 2 and min(size.values()) <= SDSC_BLOCKS < max(size.values()):
            small = min(here, key=size.get)  # old and new cards address blocks differently
            self.msg = "Card %d: use alone" % small
            here.remove(small)
        big = max(here, key=size.get)  # the driver checks blocks against its last card
        self.sd = self.spi_card(big)[0]
        self.cur, self.mode = big, "SPI"  # sd_slot is None since stop()
        for n in here:
            self.cards[n] = Card(self, n, size[n])

    def stop(self):
        for n in list(self.mounts):
            self.umount(n)
        if self.sd:
            try:
                self.settle()
            except Exception:
                pass
        super().stop()
        self.cur = None
        self.dirty = False
        self.cs(0)

    # ---- card detect, every half second, foreground or not ----
    async def background_task(self):
        while True:
            now = [None, self.present(1), self.present(2)]
            if now != self.seen:
                await sleep_ms(300)  # let the card seat, then look again
                now = [None, self.present(1), self.present(2)]
                self.cards_changed(now)
            await sleep_ms(500)

    def cards_changed(self, now):
        added = False
        for n in (1, 2):
            if self.seen[n] and not now[n]:  # taken out: forget it, don't wait on it
                if self.cards.pop(n, None) is not None and (self.cur == n or self.mode != "SPI"):
                    self.cur, self.dirty = None, False
                self.umount(n)
                if not self.cards and self.sd:
                    self.stop()
            if now[n] and not self.seen[n]:
                added = True
        self.seen = now
        if added and (self.opts[0] or self.mounts):
            # a new card needs the bus started again (start() keeps what was mounted)
            try:
                self.start()
                if self.opts[0]:
                    self.mount_all()
            except Exception as e:
                self.msg = "Mount failed: %s" % e
        self.refresh()

    def mount_all(self):
        for n in (1, 2):
            if self.present(n) and (n in self.cards or not self.cards):
                self.mount(n)


__app_export__ = DualSDApp
