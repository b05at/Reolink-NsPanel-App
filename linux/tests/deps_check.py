"""Prüft nach „apt/dnf install“ des Pakets, ob alle Laufzeit-Abhängigkeiten aus der Distribution da sind."""
import sys

sys.path.insert(0, "/usr/share/reolink-kamera")
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gst", "1.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gst  # noqa: E402,F401

import cryptography  # noqa: E402,F401

Gst.init(None)
missing = [e for e in ("playbin", "rtspsrc", "gtksink", "appsink", "audioconvert", "audioresample", "autoaudiosrc",
                       "audiotestsrc", "jpegenc", "decodebin") if Gst.ElementFactory.find(e) is None]
if missing:
    print("Fehlende GStreamer-Elemente:", missing)
    sys.exit(1)
from reolink_kamera import baichuan, icons  # noqa: E402

icons.pixbuf("doorbell", 32)   # SVG-Lader (librsvg)
key = baichuan.aes_key("n", "p")
assert baichuan.aes(key, baichuan.aes(key, b"x", True), False) == b"x"
h264 = Gst.ElementFactory.find("avdec_h264") or Gst.ElementFactory.find("openh264dec")
print("Abhängigkeiten vollständig; H.264-Decoder:", h264.get_name() if h264 else "keiner (Recommends nachinstallieren)")
