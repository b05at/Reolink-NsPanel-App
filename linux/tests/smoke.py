"""Rauchtest für CI (unter Xvfb): baut alle Fenster auf, simuliert Klingeln/Anruf, prüft Baichuan-Kodierung."""
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
os.environ["XDG_CACHE_HOME"] = os.path.join(tmp, "cache")
os.environ["XDG_DATA_HOME"] = os.path.join(tmp, "data")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import math  # noqa: E402

from reolink_kamera import baichuan, updater, webhook  # noqa: E402

# --- Baichuan / ADPCM
pcm = [int(8000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(1025)]
block = baichuan.ImaAdpcm().encode_block(pcm, 512)
assert len(block) == 516, len(block)
dec = baichuan.decode_block_high_first(block)
err = sum((a - b) ** 2 for a, b in zip(pcm, dec)) / len(pcm)
sig = sum(a * a for a in pcm) / len(pcm)
assert 10 * math.log10(sig / max(err, 1)) > 15
key = baichuan.aes_key("abc", "pw")
assert baichuan.aes(key, baichuan.aes(key, b"hallo", True), False) == b"hallo"
assert updater.is_newer("v2.12-build40", "2.11") and not updater.is_newer("v2.11-build40", "2.11")
assert webhook.icon_name("garage") == "car"
print("baichuan/updater ok")

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from reolink_kamera import app as appmod, icons, player  # noqa: E402
from reolink_kamera.config import Config  # noqa: E402

for n in icons.PATHS:
    assert icons.pixbuf(n, 24).get_width() == 24, n
print("icons ok, gtksink:", player.has_gtksink())

cfg = Config()
for i, door in ((1, False), (2, True)):
    c = {"id": cfg.new_camera_id(), "name": "Test %d" % i, "host": "127.0.0.1", "password": "x",
         "httpPort": 9, "rtspPort": 9, "doorbell": door, "lockUrl": "http://127.0.0.1:9/relay" if door else ""}
    cfg.save_camera(c)
cfg.save_webhook({"id": cfg.new_webhook_id(), "name": "Tor", "icon": "garage", "url": "http://127.0.0.1:9/x"})
cams = cfg.cameras()

app = appmod.KameraApp()
app.config = cfg
steps = []
failures = []


def step(fn):
    steps.append(fn)
    return fn


def run_steps():
    if not steps:
        app.quit_all()
        return False
    fn = steps.pop(0)
    try:
        fn()
        print("ok:", fn.__name__)
    except Exception as e:   # noqa: BLE001
        import traceback
        traceback.print_exc()
        failures.append(fn.__name__)
    return True


@step
def show_window():
    app.window.resume()
    assert app.window.get_visible()


@step
def grid():
    app.window.set_mode("grid")
    assert app.window.stack.get_visible_child_name() == "grid"
    assert all(t["player"] is not None for t in app.window.grid_tiles.values())


@step
def single():
    app.window.show_camera(cams[0]["id"], force=True)
    assert app.window.stack.get_visible_child_name() == "live"


@step
def ptz():
    app.window.toggle_ptz()
    app.window.toggle_ptz()


@step
def ring():
    app.window.on_monitor_event(True, cams[1]["id"], True)
    assert app.window.call_state == appmod.CALL_RINGING
    assert app.window.call_box.get_visible()


@step
def answer():
    app.window.answer_call()
    assert app.window.call_state == appmod.CALL_ACTIVE


@step
def hangup():
    app.window.end_call()
    assert app.window.call_state == appmod.CALL_NONE


@step
def settings():
    from reolink_kamera.ui_settings import CameraDialog, SettingsDialog, WebhookDialog
    d = SettingsDialog(app.window, cfg)
    d.destroy()
    d = CameraDialog(app.window, cams[0], False)
    assert d.result()["host"] == "127.0.0.1"
    d.destroy()
    d = WebhookDialog(app.window, cfg.webhooks()[0], cams)
    assert d.result()["icon"] == "garage"
    d.destroy()


@step
def recordings():
    from reolink_kamera.ui_recordings import RecordingsWindow
    w = RecordingsWindow(app.window, cfg, cams[0]["id"])
    w.show_all()
    w.destroy()


@step
def background():
    app.window._on_delete()
    assert not app.window.get_visible()


def on_startup(*_):
    GLib.timeout_add(1500, run_steps)


app.connect("startup", lambda *_: GLib.timeout_add(1500, run_steps))
GLib.timeout_add_seconds(60, lambda: (failures.append("timeout"), app.quit_all()))
app.run(["reolink-kamera"])
if failures:
    print("FEHLER:", failures)
    sys.exit(1)
print("UI-Rauchtest ok")
