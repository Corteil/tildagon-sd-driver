# On-badge write test for either board. Writes only in <mount>/_sd_test, reads back by
# sha256, removes the files. Also tries Remove + Mount. Run with: badge dev run
import os, time, hashlib, binascii, random
from system.scheduler import scheduler

drv = [a for a in scheduler.apps if type(a).__name__ in ("SDHexpApp", "DualSDApp")][0]
FAST = None  # True: SD 1-bit, False: SPI, None: as set in the menu (not saved either way)
was = drv.opts[2]
if FAST is not None:
    drv.opts[2] = FAST
    for i in list(drv.mounts):
        drv.remove(i)
for i in drv.CARDS:
    if not drv.mounts:
        try:
            drv.mount(i)
        except OSError as e:
            print("card", i, "not mounted:", e)
if not drv.mounts:
    raise SystemExit("no card mounted")
print("start: mode", drv.mode, "mounts", drv.mounts)

def h(b):
    return binascii.hexlify(hashlib.sha256(b).digest()).decode()[:16]

def run(path):
    d = path + "/_sd_test"
    try:
        os.mkdir(d)
    except OSError:
        pass
    want = {}
    for size in (100, 512, 4096, 65536, 300000):
        data = bytes(random.getrandbits(8) for _ in range(min(size, 4096)))
        data = (data * (size // len(data) + 1))[:size]
        f = d + "/t%d.bin" % size
        t = time.ticks_ms()
        with open(f, "wb") as fh:
            fh.write(data)
        tw = time.ticks_diff(time.ticks_ms(), t)
        want[f] = h(data)
        print("  wrote", size, "B in", tw, "ms")
    os.sync() if hasattr(os, "sync") else None
    bad = 0
    for f, w in want.items():
        t = time.ticks_ms()
        got = h(open(f, "rb").read())
        tr = time.ticks_diff(time.ticks_ms(), t)
        ok = got == w
        bad += not ok
        print("  read", f.split("/")[-1], "ok" if ok else "WRONG", tr, "ms")
    return d, want, bad

n = list(drv.mounts)[0]
path = drv.mounts[n]
d, want, bad = run(path)
print("first pass bad:", bad)

# Remove + Mount again, then check the files survived
drv.remove(n)
print("after Remove: mounts", drv.mounts, "sd", drv.sd)
drv.mount(n)
print("after Mount: mode", drv.mode, "mounts", drv.mounts)
bad2 = sum(h(open(f, "rb").read()) != w for f, w in want.items())
print("after remount bad:", bad2)

for f in want:
    os.remove(f)
os.rmdir(d)
drv.opts[2] = was
print("cleaned; entries now", len(os.listdir(path)))
print("RESULT", "PASS" if bad == 0 and bad2 == 0 else "FAIL")
