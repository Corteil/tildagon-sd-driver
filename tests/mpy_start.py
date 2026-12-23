# Run by MicroPython: loads build/<board>/app.mpy with fake badge modules and starts it.
import sys


class Any:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, n):
        return Any()

    def __call__(self, *a, **k):
        return Any()

    def __getitem__(self, n):
        return Any()

    def __bool__(self):
        return False


class App:
    def __init__(self):
        pass


class Module:
    pass


def mod(name, **kw):
    m = Module()
    for k, v in kw.items():
        setattr(m, k, v)
    sys.modules[name] = m
    if "." in name:
        parent, child = name.rsplit(".", 1)
        setattr(sys.modules[parent], child, m)


mod("app", App=App)
mod("settings", get=lambda k, d=None: d, set=Any, save=Any)
mod("machine", SDCard=Any, Pin=Any)
mod("async_helpers", sleep_ms=Any)
for name in ("system", "system.hexpansion", "system.launcher", "system.scheduler"):
    mod(name, __path__="")
mod("system.hexpansion.config", HexpansionConfig=Any)
mod("system.hexpansion.app", _=0)
mod("system.eventbus", eventbus=Any())
mod("system.hexpansion.events", HexpansionAppLauncherAddEvent=Any)
mod("system.launcher.app", AppDirAddedNotificationEvent=Any,
    AppDirRemovedNotificationEvent=Any)
mod("system.scheduler.events", RequestForegroundPushEvent=Any)
mod("app_components", Menu=Any, Notification=Any, clear_background=Any)

# the driver is loaded as "driver", since "app" is the badge's own module
sys.path.insert(0, sys.argv[1])
__import__("driver").__app_export__()
print("started")
