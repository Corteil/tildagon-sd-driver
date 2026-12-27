# Shared SD driver core for the Tildagon SD Hexpansion and Dual SD Hexpansion.
# Modelled on Nathan Dumont's SD Hexpansion app (https://github.com/hairymnstr/sdhexpansion),
# licensed under CERN-OHL-P v2 (see LICENSE.txt). Modified by Brian Corteil, December 2026:
# split into a shared core and one file per board.
# tools/build.py joins this with a board_*.py file.
import app
import os
import settings
import sys
import time
import vfs
from events.input import BUTTON_TYPES, ButtonUpEvent
from machine import SDCard
from system.hexpansion.config import HexpansionConfig
from system.eventbus import eventbus
from system.hexpansion.events import HexpansionAppLauncherAddEvent
from system.launcher.app import AppDirAddedNotificationEvent, AppDirRemovedNotificationEvent
from system.scheduler.events import RequestForegroundPushEvent
from app_components import Menu, Notification, clear_background

APPDIR = "/sdcard_apps"
NAMES = ("Auto: ", "Quiet: ")
SD_FREQ = 40_000_000
PAUSE = 500  # ms without a C before it works, after opening or a first Format
GAP = 400  # ms without an update that means it was in the background


def sdmmc():
    # Shared between SD drivers: SD/MMC slots in use, and card objects kept open. Closing
    # any SD/MMC SDCard stops the whole host, so it is only closed when the last user goes.
    r = sys.modules.get("_sdmmc")
    if r is None:
        r = sys.modules["_sdmmc"] = {"used": {}, "keep": []}
    return r


class SDBase(app.App):
    # A board sets CARDS, TITLE, KEYS, DEFAULTS and has setup(), present(n), start()
    def __init__(self, config=None):
        self.config = config or HexpansionConfig(2)
        self.opts = [bool(settings.get(k, d)) for k, d in zip(self.KEYS, self.DEFAULTS)]
        self.sd = self.sd_slot = None
        self.mode = ""
        self.cards = {}  # slot -> block device, while started
        self.mounts = {}  # slot -> mount path
        self.card = 0 if len(self.CARDS) > 1 else 1  # whose menu is shown, 0 = pick one
        self.armed = 0
        self.down = False  # C has not been let go since it last came
        self.msg = None
        self.notification = None
        self.foregrounded = False
        self.updated = self.paused = time.ticks_ms()
        self.setup()
        self.menu = Menu(self, self.entries(), select_handler=self.select_handler,
                         back_handler=self.leave)
        eventbus.on(ButtonUpEvent, self.let_go, self)
        eventbus.emit(HexpansionAppLauncherAddEvent(self.config.port, self.TITLE))
        super().__init__()

    def poll(self):
        pass

    # ---- the card ----
    def new_sdmmc(self):
        # an SD 1-bit card on a free SD/MMC slot, or None if both are taken
        c = self.config
        used = sdmmc()["used"]
        slot = 0 if 1 in used else 1
        if slot in used:
            return
        self.sd = SDCard(slot=slot, width=1, sck=c.pin[2], cmd=c.pin[1],
                         data=(c.pin[3],), freq=SD_FREQ)
        used[slot] = self
        self.sd_slot = slot
        return True

    def drop_sd(self):
        sd, slot, self.sd, self.sd_slot = self.sd, self.sd_slot, None, None
        if slot is None:
            sd.deinit()  # SPI: closes only this card's SPI bus
            return
        r = sdmmc()
        r["used"].pop(slot, None)
        r["keep"].append(sd)  # closing it now would stop the other slot too
        if not r["used"]:
            for k in r["keep"]:
                k.deinit()
            del r["keep"][:]

    def stop(self):
        for n in list(self.mounts):
            self.umount(n)
        if self.sd:
            self.drop_sd()
        self.cards = {}
        self.mode = ""

    def deinit(self):
        self.stop()  # unplugged, or another app wants the card

    # ---- mounting ----
    def mount(self, n):
        if n in self.mounts:
            return
        if n not in self.cards:
            self.start()
        if n not in self.cards:
            raise OSError("bad card %d" % n)
        if n in self.mounts:
            return
        # Stock names, as the boards' first drivers used: /sdcard, or /sdcard_<card> on a board
        # with two. Else, or if that is taken, the port comes first: it says where the card is.
        card = "_%d" % n if len(self.CARDS) > 1 else ""
        path = "/sdcard" + card
        if not self.opts[3] or path[1:] in os.listdir("/"):
            path = "/sdcard_%d%s" % (self.config.port, card)
        vfs.mount(self.cards[n], path)
        sys.path.append(path)
        eventbus.emit(AppDirAddedNotificationEvent(path + APPDIR))
        self.mounts[n] = path

    def umount(self, n):
        path = self.mounts.pop(n, None)
        if path:
            try:
                vfs.umount(path)
            except Exception:
                pass
            if path in sys.path:
                sys.path.remove(path)
            eventbus.emit(AppDirRemovedNotificationEvent(path + APPDIR))

    def remove(self, n):
        self.umount(n)
        if not self.mounts:
            self.stop()  # nothing mounted: free the bus

    def format(self, n):
        was = n in self.mounts
        self.umount(n)
        if n not in self.cards:
            self.start()
        vfs.VfsFat.mkfs(self.cards[n])
        if was:
            self.mount(n)
        elif not self.mounts:
            self.stop()

    # ---- menu: pick a card (if there are two), then Mount/Remove or Format ----
    def entries(self):
        n = self.card
        out = []
        if n:
            s = " %d" % n if len(self.CARDS) > 1 else ""
            if n in self.mounts:
                out.append("Remove" + s)
            elif self.present(n):
                out.append("Mount" + s)
            else:
                out.append("Empty" + s)
            out.append("Format" + s)
        else:
            out = ["Card %d" % i for i in self.CARDS]
        if not n or len(self.CARDS) == 1:
            out += [t + ("On" if v else "Off") for t, v in zip(NAMES, self.opts)]
            out.append("Mode: SD 1-bit" if self.opts[2] else "Mode: SPI")
            out.append("Names: Stock" if self.opts[3] else "Names: Port")
        return out

    def refresh(self):
        self.menu.menu_items[:] = self.entries()

    def show(self, card, position):
        self.card = card
        self.refresh()
        self.menu.position = position

    def leave(self):
        self.armed = 0  # Format needs both presses again
        if self.card and len(self.CARDS) > 1:
            self.show(0, self.card - 1)
        else:
            self.minimise()

    def let_go(self, event):
        if BUTTON_TYPES["CONFIRM"] in event.button:
            self.down = False

    def ignore_press(self):
        # The firmware repeats a held button, usually every 200 to 300 ms but later when the
        # badge is busy, so time alone can't tell a held C from a new one: after any C, the
        # next only works once it has been let go. The C that opens the app was pressed
        # before this could see it, and the menu opens on Remove, so there is a pause too,
        # which each C ignored starts again. update() only runs in front, and can start
        # 250 ms late, so a long time without one counts as opening.
        now = time.ticks_ms()
        down, self.down = self.down, True
        if (down or time.ticks_diff(now, self.updated) > GAP
                or time.ticks_diff(now, self.paused) < PAUSE):
            self.paused = now
            return True

    def select_handler(self, item, idx):
        if self.ignore_press():
            return
        armed, self.armed = self.armed, 0
        n = self.card
        if not n and idx < 2:
            self.notification = None
            self.show(idx + 1, 0)
            return
        s = " %d" % n if len(self.CARDS) > 1 else ""
        try:
            if idx >= 2:
                k = idx - 2
                self.opts[k] = not self.opts[k]
                settings.set(self.KEYS[k], self.opts[k])
                settings.save()
                item = self.entries()[idx]
                if k >= 2:
                    keep = list(self.mounts)  # mounted cards change over now
                    self.stop()
                    for i in keep:
                        self.mount(i)
            elif idx == 0 and n in self.mounts:
                self.remove(n)
                item = "Card%s OK to remove" % s
            elif not self.present(n):
                item = "No card" + s
            elif idx == 0:
                self.mount(n)
                item = "%s (%s)" % (self.mounts[n], self.mode)
            elif armed != n:
                self.armed = n
                self.paused = time.ticks_ms()  # a held C repeats: it must not confirm
                item = "Confirm ERASE" + s
            else:
                self.format(n)
                item = "Formatted" + s
        except Exception as e:
            item = "%s failed: %s" % (item, e)
            if not self.mounts:
                self.stop()
        self.refresh()
        self.notification = Notification(item)
        self.updated = time.ticks_ms()  # a slow mount or format is not a time in the background

    # ---- screen ----
    def draw(self, ctx):
        clear_background(ctx)
        self.menu.draw(ctx)
        # size and free space of each mounted card, in a strip over the scrolling menu lines
        if self.mounts:
            ctx.save()
            ctx.rectangle(-120, -120, 240, 44).clip()
            clear_background(ctx)
            ctx.font_size = 12
            ctx.rgb(1, 1, 1)
            for n, path in self.mounts.items():
                try:
                    s = os.statvfs(path)
                except OSError:
                    continue  # e.g. pulled out while mounted
                ctx.move_to(0, 14 * n - 112).text("%d: %.1f GB, %.1f free" % (
                    n, s[1] * s[2] / 1e9, s[1] * s[3] / 1e9))
            ctx.restore()
        if self.notification:
            self.notification.draw(ctx)

    def update(self, delta):
        now = time.ticks_ms()
        if not self.foregrounded or time.ticks_diff(now, self.updated) > GAP:
            self.paused = now
        self.poll()
        if self.msg:
            self.notification = Notification(self.msg)
            self.msg = None
            eventbus.emit(RequestForegroundPushEvent(self))
            self.foregrounded = True
        if not self.foregrounded:
            if not self.opts[1]:
                eventbus.emit(RequestForegroundPushEvent(self))
            self.foregrounded = True
        self.menu.update(delta)
        if self.notification:
            self.notification.update(delta)
        self.updated = time.ticks_ms()
