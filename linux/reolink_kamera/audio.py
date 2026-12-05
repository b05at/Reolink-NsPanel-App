"""Mikrofon (GStreamer) → 16-kHz-Mono-Samples für die Gegensprechfunktion, plus Klingelton."""
import array
import sys

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)


class Mic:
    """Nimmt vom Standard-Mikrofon (PulseAudio/PipeWire/ALSA) auf; on_samples(list[int]) läuft im GStreamer-Thread.
    Mit .send=False wird verworfen (Halten-zum-Sprechen)."""

    def __init__(self, on_samples):
        self.on_samples = on_samples
        self.send = True
        self.pipeline = Gst.parse_launch(
            "autoaudiosrc ! audioconvert ! audioresample ! "
            "audio/x-raw,format=S16LE,rate=16000,channels=1,layout=interleaved ! "
            "appsink name=sink emit-signals=true max-buffers=20 drop=true sync=false")
        sink = self.pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_sample)

    def _on_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        if self.send:
            buf = sample.get_buffer()
            data = buf.extract_dup(0, buf.get_size())
            a = array.array("h")
            a.frombytes(data[: len(data) // 2 * 2])
            if sys.byteorder == "big":
                a.byteswap()
            self.on_samples(a.tolist())
        return Gst.FlowReturn.OK

    def start(self):
        return self.pipeline.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE

    def stop(self):
        self.pipeline.set_state(Gst.State.NULL)


def chime():
    """Kurzer Zwei-Ton-Gong ohne eigene Tondateien (audiotestsrc)."""
    def tone(freq, ms, delay_ms):
        from gi.repository import GLib

        def play():
            p = Gst.parse_launch(
                "audiotestsrc wave=sine freq=%d volume=0.35 num-buffers=%d samplesperbuffer=441 ! "
                "audioconvert ! autoaudiosink" % (freq, max(1, ms // 10)))
            bus = p.get_bus()
            bus.add_signal_watch()
            bus.connect("message::eos", lambda *_: p.set_state(Gst.State.NULL))
            bus.connect("message::error", lambda *_: p.set_state(Gst.State.NULL))
            p.set_state(Gst.State.PLAYING)
            tone.keep.append(p)
            if len(tone.keep) > 6:
                tone.keep.pop(0)
            return False
        GLib.timeout_add(delay_ms, play)
    tone.keep = chime.keep
    tone(880, 350, 0)
    tone(660, 550, 380)


chime.keep = []
