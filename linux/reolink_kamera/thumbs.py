"""Vorschaubilder für Aufnahmen (320×180 JPEG) – Gegenstück zu ThumbStore.java."""
import bisect
import os
import threading
import time

from .config import DATA_DIR

WIDTH, HEIGHT = 320, 180
KEEP_S = 21 * 24 * 3600
MATCH_BEFORE, MATCH_AFTER = 15, 5

_DIR = os.path.join(DATA_DIR, "thumbs")
_lock = threading.Lock()
_index = {}
_index_mtime = -1


def _scaled_jpeg(data):
    """Verkleinert ein JPEG mit GdkPixbuf (aus GTK, von der Distribution)."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    pb = loader.get_pixbuf()
    if pb is None:
        raise IOError("Bild ungültig")
    if pb.get_width() > WIDTH:
        pb = pb.scale_simple(WIDTH, max(1, pb.get_height() * WIDTH // pb.get_width()), GdkPixbuf.InterpType.BILINEAR)
    ok, buf = pb.save_to_bufferv("jpeg", ["quality"], ["78"])
    return buf


def save_snapshot(cam_id, ts, jpeg):
    global _index_mtime
    os.makedirs(_DIR, exist_ok=True)
    data = _scaled_jpeg(jpeg)
    path = os.path.join(_DIR, "t_%s_%d.jpg" % (cam_id, int(ts)))
    with _lock:
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        _index_mtime = -1
    _prune()


def save_from_video(cam_id, rec_name, video_path):
    """Bild aus einer heruntergeladenen Aufnahme (GStreamer-Frame nach 1 s)."""
    out = _rec_file(cam_id, rec_name)
    if os.path.exists(out):
        return
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        p = Gst.parse_launch(
            'filesrc location="%s" ! decodebin ! videoconvert ! videoscale ! '
            "video/x-raw,width=%d ! jpegenc ! appsink name=s max-buffers=1 drop=true" % (video_path.replace('"', ""), WIDTH))
        sink = p.get_by_name("s")
        p.set_state(Gst.State.PAUSED)
        p.get_state(5 * Gst.SECOND)
        p.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT, 1 * Gst.SECOND)
        p.set_state(Gst.State.PLAYING)
        sample = sink.emit("try-pull-sample", 5 * Gst.SECOND)
        if sample:
            buf = sample.get_buffer()
            data = buf.extract_dup(0, buf.get_size())
            os.makedirs(_DIR, exist_ok=True)
            with open(out, "wb") as f:
                f.write(data)
        p.set_state(Gst.State.NULL)
    except Exception:   # noqa: BLE001 – Vorschaubild ist optional
        pass


def _rec_file(cam_id, rec_name):
    import hashlib
    return os.path.join(_DIR, "r_%s.jpg" % hashlib.sha1(("%s/%s" % (cam_id, rec_name)).encode()).hexdigest()[:16])


def _times(cam_id):
    global _index_mtime
    try:
        m = os.stat(_DIR).st_mtime
    except OSError:
        return []
    if m != _index_mtime:
        _index.clear()
        _index_mtime = m
    if cam_id not in _index:
        prefix = "t_%s_" % cam_id
        t = []
        for n in os.listdir(_DIR):
            if n.startswith(prefix) and n.endswith(".jpg"):
                try:
                    t.append(int(n[len(prefix):-4]))
                except ValueError:
                    pass
        _index[cam_id] = sorted(t)
    return _index[cam_id]


def find(cam_id, rec):
    with _lock:
        f = _rec_file(cam_id, rec.name)
        if os.path.exists(f):
            return f
        times = _times(cam_id)
        lo = bisect.bisect_left(times, rec.start - MATCH_BEFORE)
        best, dist = None, None
        to = max(rec.end, rec.start) + MATCH_AFTER
        for t in times[lo:]:
            if t > to:
                break
            d = abs(t - rec.start)
            if dist is None or d < dist:
                best, dist = t, d
        if best is None:
            return None
        p = os.path.join(_DIR, "t_%s_%d.jpg" % (cam_id, best))
        return p if os.path.exists(p) else None


def _prune():
    limit = time.time() - KEEP_S
    try:
        for n in os.listdir(_DIR):
            p = os.path.join(_DIR, n)
            if os.path.getmtime(p) < limit:
                os.remove(p)
    except OSError:
        pass
