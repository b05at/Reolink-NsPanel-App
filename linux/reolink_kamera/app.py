"""Hauptfenster: Livebild, Übersicht, Klingel-Anruf, Steuerknöpfe – Gegenstück zu MainActivity.java."""
import os
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Gst", "1.0")
from gi.repository import Gdk, Gio, GLib, Gst, Gtk  # noqa: E402

from . import audio, updater, webhook  # noqa: E402
from .api import ReolinkApi  # noqa: E402
from .baichuan import Talk  # noqa: E402
from .config import APP_ID, Config, cam_has_lock, cam_name  # noqa: E402
from .monitor import Monitor  # noqa: E402
from .player import Player, variants  # noqa: E402
from .ui_common import (ACCENT, AMBER, BG, TEXT, CountdownRing, confirm, icon_button, install_css,  # noqa: E402
                        pixbuf_from_jpeg, run_bg, scaled, set_class, set_icon)
from .version import VERSION  # noqa: E402



def reveal(widget):
    """show_all() für ein Element mit no_show_all (Kinder mit no_show_all bleiben versteckt)."""
    widget.set_no_show_all(False)
    widget.show_all()
    widget.set_no_show_all(True)


RING_SECONDS = 60
CALL_MAX_SECONDS = 600
RING_UNMUTE_SECONDS = 60
TALK_IDLE_CLOSE_S = 20
CALL_NONE, CALL_RINGING, CALL_ACTIVE = 0, 1, 2


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Kamera")
        self.app = app
        self.config = app.config
        self.set_default_size(960, 600)
        self.set_icon_name(APP_ID)
        self.get_style_context().add_class("kamera")
        self.connect("delete-event", self._on_delete)
        self.connect("key-press-event", self._on_key)
        self.connect("window-state-event", self._on_window_state)
        self.fullscreen_on = False

        self.cam = None
        self.api = None
        self.caps = {}
        self.mode = self.config.get("viewMode")
        self.muted = self.config.get("muted")
        self.temp_unmute_until = 0
        self.snap_mode = False
        self.snap_running = False
        self.talk = None
        self.mic = None
        self.talk_state = ""
        self.talk_last_use = 0
        self.talk_held = False
        self.siren_on = False
        self.siren_timer = 0
        self.light_on = False
        self.call_state = CALL_NONE
        self.call_started = 0
        self.call_cam = None
        self.call_timer = 0
        self.hidden_before_call = False
        self.motion_cams = set()
        self.grid_timer = 0
        self.grid_tiles = {}
        self.toast_timer = 0
        self.update_info = None

        self.player = Player(self._on_playing, self._on_play_failed, self._on_play_status)

        # ---------------- Grundaufbau: Stack mit Livebild / Übersicht / Leerzustand
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
        self.stack.get_style_context().add_class("kamera-bg")

        # Livebild
        self.video_stack = Gtk.Stack()
        self.video_stack.add_named(self.player.widget, "video")
        self.snap_img = Gtk.Image()
        self.snap_area = Gtk.EventBox()
        self.snap_area.add(self.snap_img)
        self.snap_area.connect("size-allocate", lambda *_: self._rescale_snap())
        self.video_stack.add_named(self.snap_area, "snap")
        self.msg_label = Gtk.Label(label="")
        self.msg_label.get_style_context().add_class("big-msg")
        self.msg_label.set_line_wrap(True)
        self.msg_label.set_justify(Gtk.Justification.CENTER)
        self.video_stack.add_named(self.msg_label, "msg")
        self.snap_pixbuf = None

        self.live = Gtk.Overlay()
        self.live.add(self.video_stack)
        self.live.add_overlay(self._build_top_bar())
        self.live.add_overlay(self._build_bottom_bar())
        self.ptz_box = self._build_ptz()
        self.live.add_overlay(self.ptz_box)
        self.call_box = self._build_call()
        self.live.add_overlay(self.call_box)
        self.toast = Gtk.Label()
        self.toast.get_style_context().add_class("toast")
        self.toast.set_halign(Gtk.Align.CENTER)
        self.toast.set_valign(Gtk.Align.END)
        self.toast.set_margin_bottom(84)
        self.toast.set_no_show_all(True)
        self.live.add_overlay(self.toast)
        self.stack.add_named(self.live, "live")

        # Übersicht
        self.grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                row_spacing=8, column_spacing=8, max_children_per_line=6, min_children_per_line=1)
        self.grid.set_margin_start(8)
        self.grid.set_margin_end(8)
        self.grid.set_margin_top(60)
        self.grid.set_margin_bottom(8)
        self.grid.set_valign(Gtk.Align.START)
        gscroll = Gtk.ScrolledWindow()
        gscroll.add(self.grid)
        gover = Gtk.Overlay()
        gover.add(gscroll)
        gover.add_overlay(self._build_grid_bar())
        self.stack.add_named(gover, "grid")

        # Leerzustand
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, halign=Gtk.Align.CENTER,
                        valign=Gtk.Align.CENTER)
        l1 = Gtk.Label(label="Noch keine Kamera eingerichtet")
        l1.get_style_context().add_class("call-title")
        empty.pack_start(l1, False, False, 0)
        b = Gtk.Button(label="Kamera hinzufügen")
        b.get_style_context().add_class("pill")
        b.get_style_context().add_class("primary")
        b.connect("clicked", lambda *_: self.open_settings(page="cameras", add=True))
        empty.pack_start(b, False, False, 0)
        self.stack.add_named(empty, "empty")

        # Update-Hinweis
        self.infobar = Gtk.InfoBar(message_type=Gtk.MessageType.INFO, show_close_button=True)
        self.infobar.get_style_context().add_class("update")
        self.info_label = Gtk.Label(label="", xalign=0)
        self.infobar.get_content_area().add(self.info_label)
        self.infobar.add_button("Installieren", 1)
        self.infobar.connect("response", self._on_infobar)
        self.infobar.set_no_show_all(True)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.pack_start(self.infobar, False, False, 0)
        root.pack_start(self.stack, True, True, 0)
        self.add(root)
        root.show_all()   # Überlagerungen mit no_show_all bleiben dabei versteckt

        GLib.timeout_add(500, self._tick)

    # ================================================================ Aufbau
    def _build_top_bar(self):
        bar = Gtk.Box(spacing=4, halign=Gtk.Align.FILL, valign=Gtk.Align.START)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(10)
        left = Gtk.Box(spacing=4)
        left.get_style_context().add_class("bar")
        self.cam_button = Gtk.MenuButton()
        self.cam_button.get_style_context().add_class("pill")
        self.cam_button.set_can_focus(False)
        self.cam_label = Gtk.Label(label="Kamera")
        self.cam_button.add(self.cam_label)
        self.cam_menu = Gtk.Menu()
        self.cam_button.set_popup(self.cam_menu)
        left.pack_start(self.cam_button, False, False, 0)
        self.status = Gtk.Label(label="", xalign=0)
        self.status.get_style_context().add_class("status")
        self.status.set_ellipsize(3)
        self.status.set_margin_end(8)
        left.pack_start(self.status, False, False, 0)
        bar.pack_start(left, False, False, 0)

        right = Gtk.Box(spacing=2)
        right.get_style_context().add_class("bar")
        self.btn_grid = icon_button("grid", "Übersicht aller Kameras")
        self.btn_grid.connect("clicked", lambda *_: self.set_mode("grid"))
        self.btn_rec = icon_button("library", "Aufnahmen")
        self.btn_rec.connect("clicked", lambda *_: self.open_recordings())
        self.btn_full = icon_button("fit", "Vollbild (F11)")
        self.btn_full.connect("clicked", lambda *_: self.toggle_fullscreen())
        btn_set = icon_button("settings", "Einstellungen")
        btn_set.connect("clicked", lambda *_: self.open_settings())
        for b in (self.btn_grid, self.btn_rec, self.btn_full, btn_set):
            right.pack_start(b, False, False, 0)
        bar.pack_end(right, False, False, 0)
        return bar

    def _build_grid_bar(self):
        bar = Gtk.Box(spacing=4, halign=Gtk.Align.FILL, valign=Gtk.Align.START)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(10)
        left = Gtk.Box(spacing=4)
        left.get_style_context().add_class("bar")
        title = Gtk.Label(label="Alle Kameras")
        title.set_margin_start(10)
        title.set_margin_end(10)
        left.pack_start(title, False, False, 0)
        bar.pack_start(left, False, False, 0)
        right = Gtk.Box(spacing=2)
        right.get_style_context().add_class("bar")
        b1 = icon_button("library", "Aufnahmen")
        b1.connect("clicked", lambda *_: self.open_recordings())
        b2 = icon_button("fit", "Vollbild (F11)")
        b2.connect("clicked", lambda *_: self.toggle_fullscreen())
        b3 = icon_button("settings", "Einstellungen")
        b3.connect("clicked", lambda *_: self.open_settings())
        for b in (b1, b2, b3):
            right.pack_start(b, False, False, 0)
        bar.pack_end(right, False, False, 0)
        return bar

    def _build_bottom_bar(self):
        bar = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        bar.set_margin_bottom(14)
        bar.get_style_context().add_class("bar")
        self.btn_mute = icon_button("volume_off", "Ton ein/aus")
        self.btn_mute.connect("clicked", lambda *_: self.set_muted(not self.muted))
        self.btn_talk = icon_button("mic", "Sprechen")
        self.btn_talk.connect("button-press-event", self._talk_press)
        self.btn_talk.connect("button-release-event", self._talk_release)
        self.btn_light = icon_button("light", "Scheinwerfer")
        self.btn_light.connect("clicked", lambda *_: self.toggle_light())
        self.btn_siren = icon_button("siren", "Sirene")
        self.btn_siren.connect("clicked", lambda *_: self.toggle_siren())
        self.btn_ptz = icon_button("ptz", "Schwenken / Neigen")
        self.btn_ptz.connect("clicked", lambda *_: self.toggle_ptz())
        self.btn_lock = icon_button("lock_open", "Tür öffnen")
        self.btn_lock.connect("clicked", lambda *_: self.open_lock())
        self.hook_box = Gtk.Box(spacing=2)
        for b in (self.btn_mute, self.btn_talk, self.btn_light, self.btn_siren, self.btn_ptz, self.btn_lock):
            b.set_no_show_all(True)
            bar.pack_start(b, False, False, 0)
        bar.pack_start(self.hook_box, False, False, 0)
        self.bottom_bar = bar
        return bar

    def _build_ptz(self):
        box = Gtk.Grid(row_spacing=6, column_spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        box.set_margin_end(18)
        box.get_style_context().add_class("bar")
        arrows = {"Up": ("▲", 1, 0), "Left": ("◀", 0, 1), "Right": ("▶", 2, 1), "Down": ("▼", 1, 2)}
        for op, (sym, x, y) in arrows.items():
            b = Gtk.Button(label=sym)
            b.get_style_context().add_class("round")
            b.set_can_focus(False)
            b.connect("button-press-event", lambda _w, _e, o=op: self.ptz(o))
            b.connect("button-release-event", lambda *_: self.ptz("Stop"))
            box.attach(b, x, y, 1, 1)
        zin = icon_button("plus", "Zoom +")
        zin.connect("button-press-event", lambda *_: self.ptz("ZoomInc"))
        zin.connect("button-release-event", lambda *_: self.ptz("Stop"))
        zout = icon_button("minus", "Zoom −")
        zout.connect("button-press-event", lambda *_: self.ptz("ZoomDec"))
        zout.connect("button-release-event", lambda *_: self.ptz("Stop"))
        close = icon_button("close", "Schließen")
        close.connect("clicked", lambda *_: self.toggle_ptz())
        box.attach(zin, 0, 3, 1, 1)
        box.attach(close, 1, 3, 1, 1)
        box.attach(zout, 2, 3, 1, 1)
        box.set_no_show_all(True)
        return box

    def _build_call(self):
        """Klingel-Anruf über dem Livebild: Name oben, Knöpfe unten – passt sich jedem Format an."""
        ov = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ov.set_no_show_all(True)
        ov.set_halign(Gtk.Align.FILL)
        ov.set_valign(Gtk.Align.FILL)

        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
        top.get_style_context().add_class("bar")
        top.set_margin_top(14)
        self.call_title = Gtk.Label(label="Es läutet")
        self.call_title.get_style_context().add_class("call-title")
        self.call_sub = Gtk.Label(label="")
        self.call_sub.get_style_context().add_class("call-sub")
        top.pack_start(self.call_title, False, False, 2)
        top.pack_start(self.call_sub, False, False, 2)
        for w in (top, self.call_title, self.call_sub):
            w.set_margin_start(18)
            w.set_margin_end(18)
        ov.pack_start(top, False, False, 0)

        self.mic_chip = Gtk.Label(label="● Mikrofon offen")
        self.mic_chip.get_style_context().add_class("chip")
        self.mic_chip.set_halign(Gtk.Align.CENTER)
        self.mic_chip.set_margin_top(8)
        self.mic_chip.set_no_show_all(True)
        ov.pack_start(self.mic_chip, False, False, 0)

        ov.pack_start(Gtk.Box(), True, True, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, halign=Gtk.Align.CENTER)
        panel.get_style_context().add_class("bar")
        panel.set_margin_bottom(16)
        self.call_quick = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.call_quick.set_margin_top(6)
        panel.pack_start(self.call_quick, False, False, 0)

        row = Gtk.Box(spacing=26, halign=Gtk.Align.CENTER)
        row.set_margin_start(18)
        row.set_margin_end(18)
        row.set_margin_bottom(8)

        def column(widget, text):
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            c.pack_start(widget, False, False, 0)
            lab = Gtk.Label(label=text)
            lab.get_style_context().add_class("call-label")
            c.pack_start(lab, False, False, 0)
            return c, lab

        self.btn_hangup = icon_button("call_end", "Auflegen", 34, ("call", "hangup"), BG)
        self.btn_hangup.set_halign(Gtk.Align.CENTER)
        self.btn_hangup.set_valign(Gtk.Align.CENTER)
        self.btn_hangup.connect("clicked", lambda *_: self.end_call())
        c1, _ = column(self.btn_hangup, "Auflegen")

        self.btn_speaker = icon_button("volume_off", "Lautsprecher", 30, ("call",))
        self.btn_speaker.set_halign(Gtk.Align.CENTER)
        self.btn_speaker.set_valign(Gtk.Align.CENTER)
        self.btn_speaker.connect("clicked", lambda *_: self.set_muted(not self.muted))
        c2, _ = column(self.btn_speaker, "Lautsprecher")

        self.btn_answer = icon_button("call", "Annehmen", 34, ("call", "answer"), BG)
        self.btn_answer.set_halign(Gtk.Align.CENTER)
        self.btn_answer.set_valign(Gtk.Align.CENTER)
        self.btn_answer.connect("clicked", lambda *_: self.answer_call())
        self.btn_answer.connect("button-press-event", self._call_talk_press)
        self.btn_answer.connect("button-release-event", self._call_talk_release)
        self.ring = CountdownRing(100)
        ring_ov = Gtk.Overlay()
        ring_ov.add(self.ring)
        ring_ov.add_overlay(self.btn_answer)
        c3, self.answer_label = column(ring_ov, "Annehmen")

        for c in (c1, c2, c3):
            row.pack_start(c, False, False, 0)
        panel.pack_start(row, False, False, 0)
        ov.pack_start(panel, False, False, 0)
        ov.get_style_context().add_class("call-scrim")
        return ov

    # ================================================================ Kameras / Ansicht
    def refresh_cameras(self):
        """Nach Änderungen in den Einstellungen: Menü, Knöpfe und Ansicht neu aufbauen."""
        for c in self.cam_menu.get_children():
            self.cam_menu.remove(c)
        cams = self.config.cameras()
        for cam in cams:
            it = Gtk.MenuItem(label=cam_name(cam))
            it.connect("activate", lambda _w, cid=cam["id"]: self.show_camera(cid))
            self.cam_menu.append(it)
        if len(cams) > 1:
            self.cam_menu.append(Gtk.SeparatorMenuItem())
            it = Gtk.MenuItem(label="Übersicht aller Kameras")
            it.connect("activate", lambda *_: self.set_mode("grid"))
            self.cam_menu.append(it)
        self.cam_menu.show_all()
        self.btn_grid.set_visible(len(cams) > 1)
        if not cams:
            self.player.stop()
            self.cam = None
            self.stack.set_visible_child_name("empty")
            return
        cur = self.config.current()
        if self.mode == "grid" and len(cams) > 1:
            self.set_mode("grid")
        else:
            self.show_camera(cur["id"], force=True)

    def show_camera(self, cam_id, force=False):
        cam = self.config.camera(cam_id)
        if cam is None:
            return
        same = self.cam is not None and self.cam["id"] == cam_id and self.cam == cam
        self.mode = "single"
        self.config.set("viewMode", "single")
        self.config.set("currentCam", cam_id)
        self._stop_grid()
        self.stack.set_visible_child_name("live")
        if same and not force and (self.player.playing or self.snap_mode):
            return
        self._stop_talk()
        self.ptz_box.hide()
        self.cam = cam
        self.api = ReolinkApi(cam)
        self.cam_label.set_text(cam_name(cam))
        self.caps = {"doorbell": cam.get("doorbell", False)}
        self._update_buttons()
        self._probe_caps()
        self.start_live()

    def set_mode(self, mode):
        if mode == "grid" and len(self.config.cameras()) > 1:
            self.mode = "grid"
            self.config.set("viewMode", "grid")
            self.player.stop()
            self.snap_mode = False
            self._stop_talk()
            self.stack.set_visible_child_name("grid")
            self._start_grid()
        else:
            cur = self.config.current()
            if cur:
                self.show_camera(cur["id"], force=True)

    def start_live(self):
        self.snap_mode = False
        self.video_stack.set_visible_child_name("msg")
        self.msg_label.set_text("Verbinde mit %s …" % cam_name(self.cam))
        stream = self.config.get("liveStream")
        self.player.set_muted(self._effective_muted())
        self.player.play(variants(self.api, stream, self.config.rtsp_ok(self.cam["id"])))

    def _on_playing(self, key):
        if key == "file" or self.cam is None:
            return
        self.config.set_rtsp_ok(self.cam["id"], key)
        self.snap_mode = False
        self.video_stack.set_visible_child_name("video")
        self._set_status_idle()

    def _on_play_status(self, text):
        if not self.player.playing:
            self.msg_label.set_text(text)

    def _on_play_failed(self, text):
        """Kein RTSP: Standbilder (Snap) im Sekundentakt als Ersatz."""
        if self.cam is None:
            return
        self.show_toast(text + " – zeige Standbilder", 5)
        self.snap_mode = True
        self.video_stack.set_visible_child_name("msg")
        self.msg_label.set_text("Lade Standbild …")
        if not self.snap_running:
            self.snap_running = True
            threading.Thread(target=self._snap_loop, daemon=True).start()

    def _snap_loop(self):
        fails = 0
        while self.snap_mode and self.mode == "single" and self.cam is not None:
            api = self.api
            try:
                data = api.snap(1280, 720)
                fails = 0
                GLib.idle_add(self._show_snap, data, api)
            except Exception as e:   # noqa: BLE001
                fails += 1
                if fails == 3:
                    GLib.idle_add(self.msg_label.set_text, "Kamera nicht erreichbar: %s" % e)
            time.sleep(1.0 if fails == 0 else 3.0)
        self.snap_running = False

    def _show_snap(self, data, api):
        if api is not self.api or not self.snap_mode:
            return False
        try:
            self.snap_pixbuf = pixbuf_from_jpeg(data)
        except Exception:   # noqa: BLE001
            return False
        self._rescale_snap()
        self.video_stack.set_visible_child_name("snap")
        return False

    def _rescale_snap(self):
        if self.snap_pixbuf is None:
            return
        a = self.snap_area.get_allocation()
        pb = scaled(self.snap_pixbuf, a.width, a.height)
        if pb is not None and (self.snap_img.get_pixbuf() is None or
                               self.snap_img.get_pixbuf().get_width() != pb.get_width() or self.snap_mode):
            self.snap_img.set_from_pixbuf(pb)

    # ================================================================ Fähigkeiten / Knöpfe
    def _probe_caps(self):
        api = self.api

        def probe():
            caps = {}
            try:
                caps["siren"] = api.has_siren()
            except Exception:   # noqa: BLE001
                caps["siren"] = False
            try:
                caps["light"] = api.white_led()
            except Exception:   # noqa: BLE001
                caps["light"] = None
            return caps

        def done(caps, _err):
            if api is not self.api or caps is None:
                return
            self.caps.update(caps)
            self.light_on = bool(caps.get("light"))
            self._update_buttons()
        run_bg(probe, done)

    def _update_buttons(self):
        cam = self.cam or {}
        doorbell = cam.get("doorbell", False)
        set_icon(self.btn_mute, "volume_off" if self._effective_muted() else "volume_on")
        set_class(self.btn_mute, "on", not self._effective_muted())
        self.btn_mute.show()
        self.btn_talk.show()
        set_class(self.btn_talk, "on", self.talk is not None and self.talk_state == "open")
        self.btn_light.set_visible(self.caps.get("light") is not None and not doorbell)
        set_class(self.btn_light, "warn", self.light_on)
        self.btn_siren.set_visible(bool(self.caps.get("siren")) and not doorbell)
        set_class(self.btn_siren, "warn", self.siren_on)
        self.btn_ptz.set_visible(not doorbell)
        self.btn_lock.set_visible(cam_has_lock(cam))
        for c in self.hook_box.get_children():
            self.hook_box.remove(c)
        for h in self._hooks_for(cam):
            b = icon_button(webhook.icon_name(h.get("icon")), h.get("name") or "Webhook")
            b.connect("clicked", lambda _w, hk=h: self.run_hook(hk))
            self.hook_box.pack_start(b, False, False, 0)
        self.hook_box.show_all()
        # Anruf-Schnellknöpfe
        set_icon(self.btn_speaker, "volume_off" if self._effective_muted() else "volume_on")
        set_class(self.btn_speaker, "on", not self._effective_muted())

    def _hooks_for(self, cam):
        cid = (cam or {}).get("id", "")
        return [h for h in self.config.webhooks() if h.get("url") and h.get("camId", "") in ("", cid)]

    # ================================================================ Ton / Sprechen
    def _effective_muted(self):
        return self.muted and time.time() >= self.temp_unmute_until

    def set_muted(self, muted):
        self.muted = muted
        self.temp_unmute_until = 0
        self.config.set("muted", muted)
        self.player.set_muted(self._effective_muted())
        self._update_buttons()

    def _talk_press(self, _w, ev):
        if ev.button != 1:
            return False
        if self.config.get("talkMode") == "toggle":
            if self.talk is not None and self.mic is not None and self.mic.send:
                self._stop_talk()
            else:
                self._start_talk(True)
        else:
            self.talk_held = True
            self._start_talk(True)
        return True

    def _talk_release(self, _w, ev):
        if ev.button != 1:
            return False
        if self.config.get("talkMode") != "toggle":
            self.talk_held = False
            if self.mic:
                self.mic.send = False
                if self.talk:
                    self.talk.clear()
            self.talk_last_use = time.time()
            self._update_talk_ui()
        return True

    def _start_talk(self, send):
        if self.cam is None:
            return
        self.talk_last_use = time.time()
        if self.talk is None:
            cam = self.cam
            self.talk_state = "connecting"
            self.talk = Talk(cam["host"], cam.get("user", "admin"), cam.get("password", ""),
                             lambda st, t=None: GLib.idle_add(self._on_talk_state, st))
            try:
                self.mic = audio.Mic(self.talk.write)
                if not self.mic.start():
                    raise IOError("Mikrofon lässt sich nicht öffnen")
            except Exception as e:   # noqa: BLE001
                self.show_toast("Mikrofon: %s" % e, 4)
                self.talk = None
                self.mic = None
                return
            self.talk.start()
            # Beim Sprechen Ton der Kamera hören
            if self.muted:
                self.temp_unmute_until = max(self.temp_unmute_until, time.time() + 3600)
                self.player.set_muted(False)
        if self.mic:
            self.mic.send = send
        self._update_talk_ui()

    def _on_talk_state(self, state):
        if self.talk is None:
            return False
        self.talk_state = state
        if state.startswith("talk"):
            self.show_toast("Sprechen: " + state.split(":", 1)[-1].strip(), 5)
            self._stop_talk()
        self._update_talk_ui()
        return False

    def _stop_talk(self):
        t, m = self.talk, self.mic
        self.talk = self.mic = None
        self.talk_state = ""
        self.talk_held = False
        if m:
            m.stop()
        if t:
            threading.Thread(target=t.stop, daemon=True).start()
        if self.temp_unmute_until > time.time() + RING_UNMUTE_SECONDS + 5:
            self.temp_unmute_until = 0
            self.player.set_muted(self._effective_muted())
        self._update_talk_ui()

    def _update_talk_ui(self):
        sending = self.mic is not None and self.mic.send
        set_class(self.btn_talk, "on", sending)
        set_icon(self.btn_talk, "mic" if self.talk is None or sending else "mic_off")
        if self.call_state != CALL_NONE:
            self.mic_chip.set_visible(sending)
            self.mic_chip.set_text("● Mikrofon offen" if self.talk_state == "open" else "● Verbinde Mikrofon …")
        self._update_buttons()

    # ================================================================ Steuerung
    def toggle_light(self):
        api, on = self.api, not self.light_on

        def done(_r, err):
            if err:
                self.show_toast("Scheinwerfer: %s" % err, 4)
            else:
                self.light_on = on
            self._update_buttons()
        run_bg(api.set_white_led, done, on)

    def toggle_siren(self):
        api, on = self.api, not self.siren_on
        if on and not confirm(self, "Sirene einschalten?", "Die Sirene ertönt für %d Sekunden." %
                              self.config.get("sirenSeconds"), "Sirene"):
            return

        def done(_r, err):
            if err:
                self.show_toast("Sirene: %s" % err, 4)
                return
            self.siren_on = on
            if self.siren_timer:
                GLib.source_remove(self.siren_timer)
                self.siren_timer = 0
            if on:
                self.siren_timer = GLib.timeout_add_seconds(self.config.get("sirenSeconds"), self._siren_auto_off, api)
            self._update_buttons()
        run_bg(api.siren, done, on)

    def _siren_auto_off(self, api):
        self.siren_timer = 0
        run_bg(api.siren, None, False)
        self.siren_on = False
        self._update_buttons()
        return False

    def toggle_ptz(self):
        self.ptz_box.set_visible(not self.ptz_box.get_visible())
        if self.ptz_box.get_visible():
            reveal(self.ptz_box)
        set_class(self.btn_ptz, "on", self.ptz_box.get_visible())

    def ptz(self, op):
        if self.api is not None:
            run_bg(self.api.ptz, None, op, self.config.get("ptzSpeed"))
        return False

    def open_lock(self, cam=None):
        cam = cam or self.cam
        if not cam_has_lock(cam):
            return
        if cam.get("lockConfirm", True) and not confirm(self, "Tür öffnen?", cam_name(cam), "Öffnen"):
            return
        self._call_url(cam["lockUrl"], cam.get("lockMethod", "GET"), cam.get("lockBody", ""), "Tür")

    def run_hook(self, h):
        if h.get("confirm") and not confirm(self, "%s ausführen?" % (h.get("name") or "Webhook"), "", "Ausführen"):
            return
        self._call_url(h["url"], h.get("method", "GET"), h.get("body", ""), h.get("name") or "Webhook")

    def _call_url(self, url, method, body, label):
        def done(code, err):
            if err:
                self.show_toast("%s: %s" % (label, err), 4)
            else:
                self.show_toast("%s: %s" % (label, webhook.describe(code)), 3)
        run_bg(webhook.call, done, url, method, body)

    # ================================================================ Übersicht
    def _start_grid(self):
        self._stop_grid()
        for c in self.grid.get_children():
            self.grid.remove(c)
        self.grid_tiles = {}
        live = self.config.get("gridLive")
        tw, th = self._grid_tile_size()
        for cam in self.config.cameras():
            ev = Gtk.EventBox()
            ov = Gtk.Overlay()
            stack = Gtk.Stack()
            stack.set_size_request(tw, th)
            img = Gtk.Image()
            stack.add_named(img, "snap")
            frame = Gtk.Box()
            frame.get_style_context().add_class("tile")
            frame.pack_start(stack, True, True, 0)
            ov.add(frame)
            name = Gtk.Label(label=cam_name(cam))
            name.get_style_context().add_class("tile-name")
            name.set_halign(Gtk.Align.START)
            name.set_valign(Gtk.Align.END)
            name.set_margin_start(8)
            name.set_margin_bottom(8)
            ov.add_overlay(name)
            ev.add(ov)
            ev.connect("button-release-event", lambda _w, _e, cid=cam["id"]: self.show_camera(cid, force=True))
            self.grid.add(ev)
            tile = {"img": img, "frame": frame, "stack": stack, "api": ReolinkApi(cam), "player": None,
                    "live": False, "busy": False, "size": (tw, th)}
            self.grid_tiles[cam["id"]] = tile
            if live:
                self._start_tile_live(cam["id"], tile)
        self.grid.show_all()
        self._grid_refresh()
        self.grid_timer = GLib.timeout_add_seconds(max(1, self.config.get("gridSeconds")), self._grid_refresh)

    def _grid_tile_size(self):
        w = self.stack.get_allocated_width() or self.get_allocated_width()
        n = max(1, len(self.config.cameras()))
        cols = 1 if n == 1 else 2 if n <= 4 else 3
        tw = max(200, (w - 16 - 8 * (cols - 1)) // cols) if w > 50 else 320
        return tw, tw * 9 // 16

    def _start_tile_live(self, cid, tile):
        """Eigener Sub-Stream pro Kachel (stumm); fällt bei Fehlern auf Standbilder zurück."""
        def playing(key, t=tile):
            t["live"] = True
            t["stack"].set_visible_child_name("video")

        def failed(_text, t=tile):
            t["live"] = False
            t["stack"].set_visible_child_name("snap")

        pl = Player(playing, failed)
        pl.set_muted(True)
        tile["player"] = pl
        tile["stack"].add_named(pl.widget, "video")
        remembered = (self.config.rtsp_ok(cid) or "").replace("_main|", "_sub|")
        pl.play(variants(tile["api"], "sub", remembered or None))

    def _stop_grid(self):
        if self.grid_timer:
            GLib.source_remove(self.grid_timer)
            self.grid_timer = 0
        for t in self.grid_tiles.values():
            if t.get("player"):
                t["player"].stop()
                t["player"] = None
                t["live"] = False

    def _grid_refresh(self):
        if self.mode != "grid" or not self.get_visible():
            return self.mode == "grid"
        size = self._grid_tile_size()
        for cid, t in self.grid_tiles.items():
            set_class(t["frame"], "tile-motion", cid in self.motion_cams)
            if t["size"] != size:   # Fenstergröße geändert
                t["size"] = size
                t["stack"].set_size_request(*size)
            if t["live"] or t["busy"]:
                continue
            t["busy"] = True

            def load(a=t["api"]):
                return a.snap(640, 360)

            def done(data, err, tile=t):
                tile["busy"] = False
                if err or not data or tile["live"]:
                    return
                try:
                    w, h = tile["size"]
                    tile["img"].set_from_pixbuf(scaled(pixbuf_from_jpeg(data), w, h, fill=True))
                except Exception:   # noqa: BLE001
                    pass
            run_bg(load, done)
        return True

    # ================================================================ Klingeln / Bewegung
    def on_monitor_event(self, active, cam_id, ring):
        if active:
            self.motion_cams.add(cam_id)
        else:
            self.motion_cams.discard(cam_id)
        if ring:
            self.start_ring(cam_id)
            return
        if not active or self.call_state != CALL_NONE:
            return
        visible = self.get_visible() and not self.is_minimized()
        if self.config.get("showOnMotion") and not visible:
            self.hidden_before_call = True
            self.show_camera(cam_id)
            self.present_on_top(False)
        elif visible and self.mode == "single" and (self.cam is None or self.cam["id"] != cam_id):
            self.show_camera(cam_id)

    def is_minimized(self):
        w = self.get_window()
        return bool(w and (w.get_state() & Gdk.WindowState.ICONIFIED))

    def present_on_top(self, keep_above):
        self.show()
        self.deiconify()
        self.set_keep_above(keep_above)
        self.present_with_time(Gtk.get_current_event_time() or int(time.monotonic() * 1000) & 0xFFFFFFFF)

    def start_ring(self, cam_id):
        cam = self.config.camera(cam_id)
        if cam is None:
            return
        if self.call_state == CALL_ACTIVE:
            return   # Gespräch läuft schon
        if self.call_state == CALL_NONE:
            self.hidden_before_call = not self.get_visible() or self.is_minimized()
        self.call_state = CALL_RINGING
        self.call_cam = cam_id
        self.call_started = time.time()
        self.show_camera(cam_id)
        # Ton beim Läuten eine Minute automatisch an
        self.temp_unmute_until = time.time() + RING_UNMUTE_SECONDS
        self.player.set_muted(False)
        self.present_on_top(True)
        if self.config.get("chime"):
            audio.chime()
        self.app.notify_ring(cam_name(cam))
        self.call_title.set_text(cam_name(cam))
        self.call_sub.set_text("Es läutet an der Tür")
        self.answer_label.set_text("Annehmen")
        set_icon(self.btn_answer, "call", BG)
        self._fill_call_quick(cam)
        reveal(self.call_box)
        self.mic_chip.hide()
        self.bottom_bar.hide()
        self.ptz_box.hide()
        if not self.call_timer:
            self.call_timer = GLib.timeout_add(200, self._call_tick)
        self._update_buttons()

    def _fill_call_quick(self, cam):
        for c in self.call_quick.get_children():
            self.call_quick.remove(c)
        if cam_has_lock(cam):
            b = icon_button("lock_open", "Tür öffnen")
            b.connect("clicked", lambda *_: self.open_lock(cam))
            self.call_quick.pack_start(b, False, False, 0)
        if self.caps.get("light") is not None and not cam.get("doorbell"):
            b = icon_button("light", "Scheinwerfer")
            b.connect("clicked", lambda *_: self.toggle_light())
            self.call_quick.pack_start(b, False, False, 0)
        for h in self._hooks_for(cam):
            b = icon_button(webhook.icon_name(h.get("icon")), h.get("name") or "Webhook")
            b.connect("clicked", lambda _w, hk=h: self.run_hook(hk))
            self.call_quick.pack_start(b, False, False, 0)
        self.call_quick.set_visible(bool(self.call_quick.get_children()))

    def answer_call(self):
        if self.call_state != CALL_RINGING:
            return
        self.call_state = CALL_ACTIVE
        self.call_started = time.time()
        self.call_sub.set_text("Gespräch läuft")
        self.set_muted(False)
        if self.config.get("talkMode") == "toggle":
            self._start_talk(True)
            self.answer_label.set_text("Mikrofon")
        else:
            self._start_talk(False)
            self.answer_label.set_text("Halten zum Sprechen")
        set_icon(self.btn_answer, "mic", BG)
        self._update_talk_ui()

    def _call_talk_press(self, _w, ev):
        if self.call_state != CALL_ACTIVE or ev.button != 1:
            return False
        if self.config.get("talkMode") == "toggle":
            self._start_talk(not (self.mic is not None and self.mic.send))
        else:
            self._start_talk(True)
        return True

    def _call_talk_release(self, _w, ev):
        if self.call_state != CALL_ACTIVE or ev.button != 1:
            return False
        if self.config.get("talkMode") != "toggle" and self.mic:
            self.mic.send = False
            if self.talk:
                self.talk.clear()
            self._update_talk_ui()
        return True

    def _call_tick(self):
        if self.call_state == CALL_NONE:
            self.call_timer = 0
            return False
        el = time.time() - self.call_started
        total = RING_SECONDS if self.call_state == CALL_RINGING else CALL_MAX_SECONDS
        left = total - el
        if left <= 0:
            self.call_timer = 0
            self.end_call()
            return False
        self.ring.set_fraction(left / total, ACCENT if self.call_state == CALL_RINGING else AMBER)
        if self.call_state == CALL_ACTIVE:
            self.call_sub.set_text("Gespräch läuft · %d:%02d" % (int(el) // 60, int(el) % 60))
        return True

    def end_call(self):
        was = self.call_state
        self.call_state = CALL_NONE
        if self.call_timer:
            GLib.source_remove(self.call_timer)
            self.call_timer = 0
        self._stop_talk()
        self.temp_unmute_until = 0
        if was == CALL_ACTIVE:
            self.set_muted(True)
        self.player.set_muted(self._effective_muted())
        self.call_box.hide()
        self.bottom_bar.show()
        self.set_keep_above(False)
        self._update_buttons()
        if self.hidden_before_call and was != CALL_NONE:
            self.hidden_before_call = False
            self._go_background()

    # ================================================================ Status / Zeitgeber
    def set_monitor_status(self, text):
        self._monitor_text = text
        if self.call_state == CALL_NONE:
            self._set_status_idle()

    def _set_status_idle(self):
        text = getattr(self, "_monitor_text", "")
        motion = text.startswith("Bewegung") or text.startswith("Es hat")
        self.status.set_text(text)
        set_class(self.status, "status-motion", motion)
        set_class(self.status, "status", not motion)

    def show_toast(self, text, seconds=3):
        self.toast.set_text(text)
        self.toast.show()
        if self.toast_timer:
            GLib.source_remove(self.toast_timer)
        self.toast_timer = GLib.timeout_add_seconds(seconds, self._hide_toast)

    def _hide_toast(self):
        self.toast_timer = 0
        self.toast.hide()
        return False

    def _tick(self):
        now = time.time()
        # Ton nach dem Läuten wieder aus
        if self.temp_unmute_until and now >= self.temp_unmute_until and self.call_state != CALL_ACTIVE:
            self.temp_unmute_until = 0
            self.player.set_muted(self._effective_muted())
            self._update_buttons()
        # Halten-Modus: Sprechverbindung nach Ruhezeit schließen
        if (self.talk is not None and self.call_state != CALL_ACTIVE and not self.talk_held and
                not (self.mic and self.mic.send) and now - self.talk_last_use > TALK_IDLE_CLOSE_S):
            self._stop_talk()
        return True

    # ================================================================ Fenster
    def toggle_fullscreen(self):
        if self.fullscreen_on:
            self.unfullscreen()
        else:
            self.fullscreen()

    def _on_window_state(self, _w, ev):
        self.fullscreen_on = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)
        set_icon(self.btn_full, "fill" if self.fullscreen_on else "fit")
        return False

    def _on_key(self, _w, ev):
        if ev.keyval == Gdk.KEY_F11:
            self.toggle_fullscreen()
            return True
        if ev.keyval == Gdk.KEY_Escape:
            if self.call_state != CALL_NONE:
                self.end_call()
            elif self.fullscreen_on:
                self.unfullscreen()
            return True
        return False

    def _on_delete(self, *_):
        if self.call_state != CALL_NONE:
            self.end_call()
        if self.config.get("runInBackground"):
            self._go_background()
            return True
        self.app.quit_all()
        return False

    def _go_background(self):
        self.player.stop()
        self.snap_mode = False
        self._stop_grid()
        self._stop_talk()
        self.hide()

    def resume(self):
        """Fenster (wieder) zeigen und Livebild starten."""
        self.show()
        self.present()
        if self.mode == "grid" and len(self.config.cameras()) > 1:
            self.set_mode("grid")
        elif self.config.cameras():
            if not self.player.playing and not self.snap_mode:
                self.refresh_cameras()
        else:
            self.refresh_cameras()

    # ================================================================ Dialoge / Updates
    def open_settings(self, page=None, add=False):
        from .ui_settings import SettingsDialog
        d = SettingsDialog(self, self.config, page=page, add=add)
        d.run()
        d.destroy()
        self.app.monitor.reload()
        self.app.apply_autostart()
        self.muted = self.config.get("muted")
        self.refresh_cameras()

    def open_recordings(self):
        from .ui_recordings import RecordingsWindow
        cam = self.cam or self.config.current()
        if cam is None:
            return
        RecordingsWindow(self, self.config, cam["id"]).show_all()

    def show_update(self, info):
        self.update_info = info
        if info is None:
            self.infobar.hide()
            return
        self.info_label.set_text("Update auf Version %s verfügbar" % info["version"])
        reveal(self.infobar)

    def _on_infobar(self, _bar, resp):
        if resp == 1 and self.update_info:
            from .ui_settings import install_update
            install_update(self, self.update_info)
        else:
            self.infobar.hide()


class KameraApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.config = Config()
        self.window = None
        self.monitor = None
        self.held = False
        self.add_main_option("background", ord("b"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Im Hintergrund starten (nur Überwachung, Fenster bei Klingeln)", None)
        self.add_main_option("version", ord("v"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Version anzeigen", None)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        install_css()
        self.window = MainWindow(self)
        self.monitor = Monitor(self.config,
                               lambda a, c, r: GLib.idle_add(self.window.on_monitor_event, a, c, r),
                               lambda t: GLib.idle_add(self.window.set_monitor_status, t))
        self.monitor.start()
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit_all())
        self.add_action(quit_action)
        show_action = Gio.SimpleAction.new("show", None)
        show_action.connect("activate", lambda *_: self.window.resume())
        self.add_action(show_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        # Hintergrundbetrieb: Anwendung läuft weiter, auch wenn das Fenster versteckt ist
        self.hold()
        self.held = True
        GLib.timeout_add_seconds(20, self._update_check)
        GLib.timeout_add_seconds(3600, self._update_check)

    def do_command_line(self, cmdline):
        opts = cmdline.get_options_dict().end().unpack()
        if opts.get("version"):
            cmdline.print_literal("Kamera %s\n" % VERSION)
            return 0
        if opts.get("background") and not self.window.get_visible():
            self.window.refresh_cameras()
            self.window._go_background()
        else:
            self.window.resume()
        return 0

    def do_activate(self):
        self.window.resume()

    def quit_all(self):
        if self.monitor:
            self.monitor.stop()
        if self.window:
            self.window.player.stop()
            self.window._stop_grid()
            self.window._stop_talk()
        if self.held:
            self.release()
            self.held = False
        self.quit()

    def notify_ring(self, name):
        n = Gio.Notification.new("Es läutet")
        n.set_body(name)
        n.set_priority(Gio.NotificationPriority.URGENT)
        n.set_default_action("app.show")
        self.send_notification("ring", n)

    def apply_autostart(self):
        """Autostart-Eintrag (~/.config/autostart) passend zur Einstellung „Beim Anmelden starten“."""
        d = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart")
        path = os.path.join(d, APP_ID + ".desktop")
        if self.config.get("autostart"):
            os.makedirs(d, exist_ok=True)
            with open(path, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Kamera\nExec=reolink-kamera --background\n"
                        "Icon=%s\nX-GNOME-Autostart-enabled=true\nNoDisplay=false\n" % APP_ID)
        elif os.path.exists(path):
            os.remove(path)

    def _update_check(self):
        if not self.config.get("autoUpdate") or VERSION == "dev":
            return True
        if time.time() - self.config.get("lastUpdateCheck") < 20 * 3600:
            if self.config.get("updateVersion") and updater.is_newer(self.config.get("updateVersion"), VERSION):
                pass   # bekannt, aber Details neu laden
            else:
                return True

        def done(info, err):
            if err:
                return
            self.config.set("lastUpdateCheck", time.time())
            self.config.set("updateVersion", info["version"] if info else "")
            if info and info.get("url"):
                self.window.show_update(info)
        run_bg(updater.check, done)
        return True


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv)
    if "--version" in argv[1:] or "-v" in argv[1:]:
        print("Kamera %s" % VERSION)
        return 0
    Gst.init(None)
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Kamera")
    app = KameraApp()
    return app.run(argv)
