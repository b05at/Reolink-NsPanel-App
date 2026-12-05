"""Gemeinsame GTK-Bausteine: Farben/CSS, Symbolknöpfe, Hintergrund-Aufgaben, Countdown-Ring."""
import math
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import icons  # noqa: E402

# Farbschema ohne Rot/Grün: Blau = OK/aktiv, Gelb = Bewegung/Hinweis/Auflegen
BG = "#0E1116"
SURFACE = "#1B2129"
PRESSED = "#2C3644"
TEXT = "#F2F4F7"
DIM = "#9AA4B2"
ACCENT = "#4FA3F7"
AMBER = "#FFC93C"

CSS = """
.kamera, .kamera-bg { background-color: %(BG)s; color: %(TEXT)s; }
.kamera dialog, .kamera-dialog { background-color: %(BG)s; color: %(TEXT)s; }
.bar { background-color: rgba(14,17,22,0.82); border-radius: 22px; padding: 6px; }
.toast { background-color: rgba(27,33,41,0.95); border-radius: 16px; padding: 8px 16px; color: %(TEXT)s; }
.status { color: %(DIM)s; }
.status-motion { color: %(AMBER)s; font-weight: bold; }
button.round { border-radius: 999px; min-width: 44px; min-height: 44px; padding: 0; margin: 2px;
               background-image: none; background-color: %(SURFACE)s; border: none; box-shadow: none; color: %(TEXT)s; }
button.round:hover { background-color: %(PRESSED)s; }
button.round.on { background-color: %(ACCENT)s; }
button.round.warn { background-color: %(AMBER)s; color: %(BG)s; }
button.pill { border-radius: 999px; padding: 6px 14px; background-image: none; background-color: %(SURFACE)s;
              border: none; box-shadow: none; color: %(TEXT)s; }
button.pill:hover { background-color: %(PRESSED)s; }
button.primary { background-color: %(ACCENT)s; color: %(BG)s; font-weight: bold; }
button.primary:hover { background-color: #6DB4F9; }
.call-scrim { background-color: rgba(0,0,0,0.72); }
.call-title { font-size: 26px; font-weight: bold; color: %(TEXT)s; }
.call-sub { font-size: 15px; color: %(DIM)s; }
button.call { border-radius: 999px; min-width: 76px; min-height: 76px; padding: 0; background-image: none;
              border: none; box-shadow: none; background-color: %(SURFACE)s; }
button.call.answer { background-color: %(ACCENT)s; }
button.call.hangup { background-color: %(AMBER)s; }
button.call.on { background-color: %(ACCENT)s; }
.call-label { color: %(TEXT)s; font-size: 13px; }
.chip { background-color: %(ACCENT)s; color: %(BG)s; border-radius: 999px; padding: 4px 12px; font-weight: bold; }
.tile { background-color: %(SURFACE)s; border-radius: 14px; }
.tile-motion { border: 3px solid %(AMBER)s; }
.tile-name { background-color: rgba(14,17,22,0.75); border-radius: 10px; padding: 2px 8px; color: %(TEXT)s; }
.big-msg { font-size: 18px; color: %(DIM)s; }
.section { font-weight: bold; color: %(ACCENT)s; margin-top: 10px; }
.hint { color: %(DIM)s; font-size: 12px; }
list, row { background-color: %(BG)s; color: %(TEXT)s; }
row:hover { background-color: %(SURFACE)s; }
infobar.update revealer > box { background-color: %(SURFACE)s; color: %(TEXT)s; }
""" % dict(BG=BG, SURFACE=SURFACE, PRESSED=PRESSED, TEXT=TEXT, DIM=DIM, ACCENT=ACCENT, AMBER=AMBER)


def install_css():
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    prov = Gtk.CssProvider()
    prov.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def icon_button(name, tooltip, size=24, css=("round",), color=TEXT):
    b = Gtk.Button()
    b.set_image(icons.image(name, size, color))
    b.set_always_show_image(True)
    b.set_tooltip_text(tooltip)
    b.set_relief(Gtk.ReliefStyle.NONE)
    b.set_can_focus(False)
    for c in css:
        b.get_style_context().add_class(c)
    b.icon_name = name
    b.icon_size = size
    return b


def set_icon(button, name, color=TEXT):
    button.set_image(icons.image(name, getattr(button, "icon_size", 24), color))
    button.icon_name = name


def set_class(widget, cls, on):
    ctx = widget.get_style_context()
    if on:
        ctx.add_class(cls)
    else:
        ctx.remove_class(cls)


def run_bg(fn, done=None, *args):
    """fn(*args) im Hintergrund; done(result, error) danach im GTK-Thread."""
    def work():
        try:
            res, err = fn(*args), None
        except Exception as e:   # noqa: BLE001
            res, err = None, e
        if done:
            GLib.idle_add(lambda: (done(res, err), False)[1])
    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


def confirm(parent, title, text, ok="OK"):
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.QUESTION,
                          buttons=Gtk.ButtonsType.NONE, text=title)
    if text:
        d.format_secondary_text(text)
    d.add_buttons("Abbrechen", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
    d.set_default_response(Gtk.ResponseType.OK)
    r = d.run()
    d.destroy()
    return r == Gtk.ResponseType.OK


def info(parent, title, text=""):
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.INFO,
                          buttons=Gtk.ButtonsType.OK, text=title)
    if text:
        d.format_secondary_text(text)
    d.run()
    d.destroy()


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


class CountdownRing(Gtk.DrawingArea):
    """Ring um den Annehmen-Knopf, der in der Klingelzeit abläuft."""

    def __init__(self, size=96):
        super().__init__()
        self.set_size_request(size, size)
        self.fraction = 1.0
        self.color = ACCENT
        self.connect("draw", self._draw)

    def set_fraction(self, f, color=None):
        self.fraction = max(0.0, min(1.0, f))
        if color:
            self.color = color
        self.queue_draw()

    def _draw(self, _w, cr):
        a = self.get_allocation()
        r = min(a.width, a.height) / 2.0 - 4
        cx, cy = a.width / 2.0, a.height / 2.0
        cr.set_line_width(5)
        cr.set_source_rgba(1, 1, 1, 0.15)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.stroke()
        cr.set_source_rgb(*hex_rgb(self.color))
        cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * self.fraction)
        cr.stroke()
        return False


def scaled(pixbuf, w, h, fill=False):
    """Seitenverhältnis-treu einpassen (fill=True: zuschneiden statt Ränder)."""
    from gi.repository import GdkPixbuf
    if pixbuf is None or w < 2 or h < 2:
        return pixbuf
    pw, ph = pixbuf.get_width(), pixbuf.get_height()
    s = max(w / pw, h / ph) if fill else min(w / pw, h / ph)
    nw, nh = max(1, int(pw * s)), max(1, int(ph * s))
    out = pixbuf.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
    if fill and (nw > w or nh > h):
        out = out.new_subpixbuf((nw - min(nw, w)) // 2, (nh - min(nh, h)) // 2, min(nw, w), min(nh, h))
    return out


def pixbuf_from_jpeg(data):
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    return loader.get_pixbuf()
