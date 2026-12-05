"""Livebild über GStreamer (playbin + gtksink) mit automatischer Wahl der RTSP-Variante."""
import gi
gi.require_version("Gst", "1.0")
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gst, Gtk  # noqa: E402

Gst.init(None)

FIRST_FRAME_TIMEOUT_MS = 9000


def has_gtksink():
    return Gst.ElementFactory.find("gtksink") is not None


def variants(api, stream, remembered=None):
    """(Schlüssel, URL, Transport) – die zuletzt funktionierende zuerst. Schlüssel enthält keine Zugangsdaten."""
    out = []
    if api.rtsp_path:
        out += [("custom|tcp", api.rtsp_url(stream), "tcp"), ("custom|udp", api.rtsp_url(stream), "udp")]
    else:
        streams = [stream] + (["sub"] if stream == "main" else [])
        for s in streams:
            for prefix in ("", "h264", "h265"):
                for proto in ("tcp", "udp"):
                    path = prefix + "Preview_01_" + s
                    out.append(("%s|%s" % (path, proto), api.rtsp_custom(path), proto))
    if remembered:
        out.sort(key=lambda v: v[0] != remembered)
    return out


class Player:
    """Spielt eine Liste von Varianten der Reihe nach, bis ein Bild kommt.
    Rückrufe: on_playing(key), on_failed(text), on_status(text)."""

    def __init__(self, on_playing, on_failed, on_status=None):
        self.on_playing, self.on_failed, self.on_status = on_playing, on_failed, on_status or (lambda t: None)
        self.sink = Gst.ElementFactory.make("gtksink", "video")
        self.widget = self.sink.props.widget if self.sink else Gtk.Label(label="GStreamer-Plugin gtksink fehlt")
        self.playbin = None
        self._variants = []
        self._idx = 0
        self._timer = 0
        self._playing = False
        self._muted = True
        self._proto = "tcp"
        self._gen = 0

    # ---------------------------------------------------------------- Steuerung
    def play(self, variant_list):
        self.stop()
        self._variants = list(variant_list)
        self._idx = 0
        self._try()

    def play_uri(self, uri):
        """Lokale Datei / beliebige URI ohne Variantenwahl (Aufnahmen)."""
        self.stop()
        self._variants = [("file", uri, "tcp")]
        self._idx = 0
        self._try(no_timeout=True)

    def stop(self):
        self._gen += 1
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self.playbin:
            self.playbin.set_state(Gst.State.NULL)
            bus = self.playbin.get_bus()
            bus.remove_signal_watch()
            self.playbin = None
        self._playing = False

    def set_muted(self, muted):
        self._muted = muted
        if self.playbin:
            self.playbin.set_property("mute", muted)

    def pause(self, paused):
        if self.playbin:
            self.playbin.set_state(Gst.State.PAUSED if paused else Gst.State.PLAYING)

    def position(self):
        if not self.playbin:
            return 0, 0
        ok1, pos = self.playbin.query_position(Gst.Format.TIME)
        ok2, dur = self.playbin.query_duration(Gst.Format.TIME)
        return (pos if ok1 else 0) / Gst.SECOND, (dur if ok2 else 0) / Gst.SECOND

    def seek(self, seconds):
        if self.playbin:
            self.playbin.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                                     int(max(0, seconds) * Gst.SECOND))

    @property
    def playing(self):
        return self._playing

    # ---------------------------------------------------------------- intern
    def _try(self, no_timeout=False):
        if self.sink is None:
            self.on_failed("GStreamer-Plugin „gtksink“ fehlt (Paket gstreamer1.0-gtk3 bzw. gstreamer1-plugins-good-gtk)")
            return
        if self._idx >= len(self._variants):
            self.on_failed("Kein Livebild – RTSP in der Kamera aktiviert?")
            return
        key, uri, proto = self._variants[self._idx]
        self._proto = proto
        gen = self._gen
        pb = Gst.ElementFactory.make("playbin", None)
        if pb is None:
            self.on_failed("GStreamer „playbin“ fehlt (gstreamer1.0-plugins-base)")
            return
        pb.set_property("uri", uri)
        pb.set_property("video-sink", self.sink)
        pb.set_property("mute", self._muted)
        pb.connect("source-setup", self._source_setup)
        bus = pb.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_message, gen)
        self.playbin = pb
        if key != "file":
            self.on_status("Verbinde (%d/%d) …" % (self._idx + 1, len(self._variants)))
        self._add_probe(gen)
        pb.set_state(Gst.State.PLAYING)
        if not no_timeout:
            self._timer = GLib.timeout_add(FIRST_FRAME_TIMEOUT_MS, self._timeout, gen)

    def _add_probe(self, gen):
        """Erstes Bild am Videoausgang = Variante funktioniert."""
        pad = self.sink.get_static_pad("sink")
        if pad is None:
            return

        def probe(_pad, _info):
            GLib.idle_add(self._first_frame, gen)
            return Gst.PadProbeReturn.REMOVE
        pad.add_probe(Gst.PadProbeType.BUFFER, probe)

    def _first_frame(self, gen):
        if gen == self._gen and not self._playing:
            self._playing = True
            if self._timer:
                GLib.source_remove(self._timer)
                self._timer = 0
            self.on_playing(self._variants[self._idx][0])
        return False

    def _reconnect(self, gen):
        if gen == self._gen:
            self._try()
        return False

    def _source_setup(self, _pb, source):
        f = source.get_factory()
        if f and f.get_name() == "rtspsrc":
            source.set_property("protocols", "tcp" if self._proto == "tcp" else "udp")
            source.set_property("latency", 200)
            try:
                source.set_property("tls-validation-flags", 0)
            except TypeError:
                pass

    def _next(self, gen):
        if gen != self._gen:
            return
        idx = self._idx + 1
        variants_left = self._variants
        self.stop()
        self._variants = variants_left
        self._idx = idx
        self._try()

    def _timeout(self, gen):
        self._timer = 0
        if gen == self._gen and not self._playing:
            self._next(gen)
        return False

    def _on_message(self, _bus, msg, gen):
        if gen != self._gen:
            return
        t = msg.type
        if t == Gst.MessageType.ERROR:
            err, _dbg = msg.parse_error()
            if self._variants and self._variants[self._idx][0] == "file":
                self.on_failed("Wiedergabe fehlgeschlagen: %s" % err.message)
                self.stop()
            elif not self._playing:
                GLib.idle_add(self._next, gen)
            else:   # lief schon – Verbindung abgerissen: gleiche Variante neu starten
                v, i = self._variants, self._idx
                self.stop()
                self._variants, self._idx = v, i
                self.on_status("Verbindung unterbrochen – verbinde neu …")
                GLib.timeout_add(1500, self._reconnect, self._gen)
        elif t == Gst.MessageType.EOS:
            if self._variants and self._variants[self._idx][0] == "file":
                self.on_status("Ende")
