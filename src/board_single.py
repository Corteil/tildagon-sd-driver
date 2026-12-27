# Board file: Nathan Dumont's SD Hexpansion (https://github.com/hairymnstr/sdhexpansion).
# Licensed under CERN-OHL-P v2. Modified by Brian Corteil, October to December 2026.
#
# CS HS1, MOSI HS2, SCK HS3, MISO HS4, card power switch on LS1. Card detect is not used:
# the socket's second contact is not connected.


class SDHexpApp(SDBase):
    CARDS = (1,)
    TITLE = "SD Card"
    KEYS = ("sdhexp_automount", "sdhexp_quiet", "sdhexp_sdmode", "sdhexp_stock")
    DEFAULTS = (False, False, False, False)

    def setup(self):
        self.power = self.config.ls_pin[0]
        self.power.init(self.power.OUT)
        self.power.on()
        self.pending = self.opts[0]  # auto mount, once the app is running

    def present(self, n):
        return True

    def poll(self):
        if self.pending:
            self.pending = False
            try:
                self.mount(1)
            except Exception as e:
                self.stop()
                self.msg = "Mount failed: %s" % e
            self.refresh()

    def start(self):
        # Afresh, as the card may have been swapped. SD 1-bit falls back to SPI.
        c = self.config
        for fast in (True, False) if self.opts[2] else (False,):
            if self.sd:
                self.drop_sd()
            try:
                # A card in SPI mode stays in it until its power goes. The lines' pull-ups keep
                # an idle card alive with the switch off, so hold the lines low meanwhile.
                self.power.off()
                for p in c.pin:
                    p.init(p.OUT, value=0)
                time.sleep_ms(100)
                for p in c.pin:
                    p.init(p.IN)
                self.power.on()
                time.sleep_ms(100)
                if fast:
                    if not self.new_sdmmc():
                        raise OSError("both SD/MMC slots in use")
                else:
                    self.sd = SDCard(slot=3, sck=c.pin[2], cs=c.pin[0], mosi=c.pin[1],
                                     miso=c.pin[3])
                self.sd.info()
                self.cards = {1: self.sd}
                self.mode = "SD 1-bit" if fast else "SPI"
                return
            except Exception as e:
                err = e
        if self.sd:
            self.drop_sd()
        if err.args and err.args[0] == -259:  # ESP_ERR_INVALID_STATE
            raise OSError("SPI in use (HDMI?)")
        raise OSError("no card?")


__app_export__ = SDHexpApp
