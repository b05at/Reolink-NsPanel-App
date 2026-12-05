"""Aufnahmen: Tagesliste mit Vorschaubildern, Herunterladen und Wiedergabe mit Spulen."""
import datetime
import os
import shutil
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

from . import icons, thumbs  # noqa: E402
from .api import ReolinkApi  # noqa: E402
from .config import CACHE_DIR, cam_name  # noqa: E402
from .player import Player  # noqa: E402
from .ui_common import TEXT, icon_button, run_bg, set_icon  # noqa: E402

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
KEEP_DOWNLOADS = 30


class RecordingsWindow(Gtk.Window):
    def __init__(self, parent, config, cam_id):
        super().__init__(title="Aufnahmen")
        self.set_transient_for(parent)
        self.set_default_size(760, 640)
        self.get_style_context().add_class("kamera")
        self.config = config
        self.day = datetime.date.today()
        self.cam = config.camera(cam_id)
        self.api = ReolinkApi(self.cam)
        self.gen = 0

        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        v.set_margin_start(12)
        v.set_margin_end(12)
        v.set_margin_top(12)
        v.set_margin_bottom(12)
        head = Gtk.Box(spacing=6)
        self.c_cam = Gtk.ComboBoxText()
        for c in config.cameras():
            self.c_cam.append(c["id"], cam_name(c))
        self.c_cam.set_active_id(cam_id)
        self.c_cam.connect("changed", self._cam_changed)
        head.pack_start(self.c_cam, False, False, 0)
        prev = icon_button("chev_left", "Vortag")
        prev.connect("clicked", lambda *_: self._shift(-1))
        self.day_label = Gtk.Label(label="")
        self.day_label.set_size_request(220, -1)
        nxt = icon_button("chev_right", "Nächster Tag")
        nxt.connect("clicked", lambda *_: self._shift(1))
        self.btn_next = nxt
        today = icon_button("today", "Heute")
        today.connect("clicked", lambda *_: self._set_day(datetime.date.today()))
        for w in (prev, self.day_label, nxt, today):
            head.pack_start(w, False, False, 0)
        v.pack_start(head, False, False, 0)
        self.status = Gtk.Label(label="", xalign=0)
        self.status.get_style_context().add_class("hint")
        v.pack_start(self.status, False, False, 0)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list.connect("row-activated", lambda _l, row: self._open(row.rec))
        sw = Gtk.ScrolledWindow()
        sw.set_overlay_scrolling(False)
        sw.add(self.list)
        v.pack_start(sw, True, True, 0)
        self.add(v)
        self._set_day(self.day)

    def _cam_changed(self, combo):
        cam = self.config.camera(combo.get_active_id())
        if cam:
            self.cam = cam
            self.api = ReolinkApi(cam)
            self._load()

    def _shift(self, days):
        d = self.day + datetime.timedelta(days=days)
        if d <= datetime.date.today():
            self._set_day(d)

    def _set_day(self, d):
        self.day = d
        today = datetime.date.today()
        name = "Heute" if d == today else "Gestern" if d == today - datetime.timedelta(days=1) else WEEKDAYS[d.weekday()]
        self.day_label.set_text("%s, %s" % (name, d.strftime("%d.%m.%Y")))
        self.btn_next.set_sensitive(d < today)
        self._load()

    def _load(self):
        self.gen += 1
        gen = self.gen
        for c in self.list.get_children():
            self.list.remove(c)
        self.status.set_text("Suche Aufnahmen …")
        api, day, stream = self.api, self.day, self.config.get("recStream")

        def done(recs, err):
            if gen != self.gen:
                return
            if err:
                self.status.set_text("Fehler: %s" % err)
                return
            self.status.set_text("%d Aufnahme(n)" % len(recs) if recs else "Keine Aufnahmen an diesem Tag")
            for r in recs:
                self._add_row(r)
            self.list.show_all()
        run_bg(api.search, done, day, stream)

    def _add_row(self, rec):
        row = Gtk.ListBoxRow()
        row.rec = rec
        h = Gtk.Box(spacing=12)
        h.set_margin_top(4)
        h.set_margin_bottom(4)
        img = Gtk.Image()
        img.set_size_request(160, 90)
        path = thumbs.find(self.cam["id"], rec)
        if path:
            try:
                img.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 160, 90, True))
            except GLib.Error:
                img.set_from_pixbuf(icons.pixbuf("videocam", 40, TEXT))
        else:
            img.set_from_pixbuf(icons.pixbuf("videocam", 40, TEXT))
        h.pack_start(img, False, False, 0)
        t = datetime.datetime.fromtimestamp(rec.start)
        dur = max(0, int(rec.end - rec.start))
        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        title = Gtk.Label(label=t.strftime("%H:%M:%S"), xalign=0)
        title.get_style_context().add_class("call-sub")
        vb.pack_start(title, False, False, 0)
        sub = Gtk.Label(label="%d:%02d min · %.1f MB" % (dur // 60, dur % 60, rec.size / 1e6), xalign=0)
        sub.get_style_context().add_class("hint")
        vb.pack_start(sub, False, False, 0)
        h.pack_start(vb, True, True, 0)
        h.pack_end(icons.image("play", 28, TEXT), False, False, 8)
        row.add(h)
        self.list.add(row)

    def _open(self, rec):
        PlaybackWindow(self, self.config, self.cam, self.api, rec).show_all()


def _download_dir(cam_id):
    d = os.path.join(CACHE_DIR, "recordings", cam_id)
    os.makedirs(d, exist_ok=True)
    return d


def _prune(d):
    files = sorted((os.path.join(d, f) for f in os.listdir(d) if not f.endswith(".part")), key=os.path.getmtime)
    for f in files[:-KEEP_DOWNLOADS]:
        try:
            os.remove(f)
        except OSError:
            pass


class PlaybackWindow(Gtk.Window):
    def __init__(self, parent, config, cam, api, rec):
        super().__init__(title="%s – %s" % (cam_name(cam), datetime.datetime.fromtimestamp(rec.start).strftime("%d.%m. %H:%M:%S")))
        self.set_transient_for(parent)
        self.set_default_size(900, 600)
        self.get_style_context().add_class("kamera")
        self.cam, self.api, self.rec = cam, api, rec
        self.cancel = False
        self.path = os.path.join(_download_dir(cam["id"]), rec.name.rsplit("/", 1)[-1])
        self.player = Player(lambda k: None, self._failed, lambda t: None)
        self.player.set_muted(False)
        self.seeking = False

        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.stack = Gtk.Stack()
        self.stack.add_named(self.player.widget, "video")
        prog = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.prog_label = Gtk.Label(label="Lade Aufnahme …")
        self.prog_bar = Gtk.ProgressBar()
        self.prog_bar.set_size_request(320, -1)
        prog.pack_start(self.prog_label, False, False, 0)
        prog.pack_start(self.prog_bar, False, False, 0)
        self.stack.add_named(prog, "progress")
        v.pack_start(self.stack, True, True, 0)

        ctl = Gtk.Box(spacing=8)
        ctl.set_margin_start(10)
        ctl.set_margin_end(10)
        ctl.set_margin_top(6)
        ctl.set_margin_bottom(8)
        self.btn_play = icon_button("play", "Wiedergabe / Pause")
        self.btn_play.connect("clicked", lambda *_: self._toggle())
        self.paused = False
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.5)
        self.scale.set_draw_value(False)
        self.scale.connect("button-press-event", lambda *_: setattr(self, "seeking", True))
        self.scale.connect("button-release-event", self._seek_done)
        self.time_label = Gtk.Label(label="0:00 / 0:00")
        self.btn_mute = icon_button("volume_on", "Ton")
        self.btn_mute.connect("clicked", lambda *_: self._mute())
        self.muted = False
        save = icon_button("add", "Speichern unter …")
        save.connect("clicked", lambda *_: self._save())
        self.btn_save = save
        save.set_sensitive(False)
        ctl.pack_start(self.btn_play, False, False, 0)
        ctl.pack_start(self.scale, True, True, 0)
        ctl.pack_start(self.time_label, False, False, 0)
        ctl.pack_start(self.btn_mute, False, False, 0)
        ctl.pack_start(save, False, False, 0)
        v.pack_start(ctl, False, False, 0)
        self.add(v)
        self.connect("destroy", self._closed)
        self.stack.set_visible_child_name("progress")
        self.timer = GLib.timeout_add(500, self._tick)
        if os.path.exists(self.path):
            GLib.idle_add(self._play)
        else:
            threading.Thread(target=self._download, daemon=True).start()

    def _download(self):
        def progress(done, total):
            if total:
                GLib.idle_add(self.prog_bar.set_fraction, done / float(total))
                GLib.idle_add(self.prog_label.set_text, "Lade Aufnahme … %.1f / %.1f MB" % (done / 1e6, total / 1e6))
            return not self.cancel
        try:
            self.api.download(self.rec, self.path, progress)
        except Exception as e:   # noqa: BLE001
            if not self.cancel:
                GLib.idle_add(self.prog_label.set_text, "Download fehlgeschlagen: %s" % e)
            return
        if self.cancel:
            return
        _prune(os.path.dirname(self.path))
        thumbs.save_from_video(self.cam["id"], self.rec.name, self.path)
        GLib.idle_add(self._play)

    def _play(self):
        self.stack.set_visible_child_name("video")
        self.btn_save.set_sensitive(True)
        self.player.play_uri(GLib.filename_to_uri(self.path, None))
        set_icon(self.btn_play, "play")
        return False

    def _failed(self, text):
        self.stack.set_visible_child_name("progress")
        self.prog_label.set_text(text)

    def _toggle(self):
        self.paused = not self.paused
        self.player.pause(self.paused)

    def _mute(self):
        self.muted = not self.muted
        self.player.set_muted(self.muted)
        set_icon(self.btn_mute, "volume_off" if self.muted else "volume_on")

    def _seek_done(self, *_):
        self.player.seek(self.scale.get_value())
        self.seeking = False
        return False

    def _tick(self):
        pos, dur = self.player.position()
        if dur > 0:
            self.scale.set_range(0, dur)
            if not self.seeking:
                self.scale.set_value(pos)
            self.time_label.set_text("%d:%02d / %d:%02d" % (pos // 60, pos % 60, dur // 60, dur % 60))
        return True

    def _save(self):
        d = Gtk.FileChooserDialog(title="Aufnahme speichern", transient_for=self, action=Gtk.FileChooserAction.SAVE)
        d.add_buttons("Abbrechen", Gtk.ResponseType.CANCEL, "Speichern", Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        t = datetime.datetime.fromtimestamp(self.rec.start)
        d.set_current_name("%s_%s.mp4" % (cam_name(self.cam).replace(" ", "_"), t.strftime("%Y-%m-%d_%H-%M-%S")))
        videos = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS)
        if videos:
            d.set_current_folder(videos)
        if d.run() == Gtk.ResponseType.OK:
            target = d.get_filename()
            run_bg(shutil.copyfile, None, self.path, target)
        d.destroy()

    def _closed(self, *_):
        self.cancel = True
        GLib.source_remove(self.timer)
        self.player.stop()
