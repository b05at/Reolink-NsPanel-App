"""Einstellungen: Allgemein, Kameras, Webhooks, Updates – Gegenstück zu Settings-/CameraEdit-/WebhookEditActivity."""
import os
import shutil
import sys

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import icons, updater, webhook  # noqa: E402
from .api import ApiError, ReolinkApi  # noqa: E402
from .config import cam_name  # noqa: E402
from .ui_common import TEXT, confirm, run_bg  # noqa: E402
from .version import VERSION  # noqa: E402


def _grid():
    g = Gtk.Grid(row_spacing=8, column_spacing=12)
    g.set_margin_start(16)
    g.set_margin_end(16)
    g.set_margin_top(12)
    g.set_margin_bottom(12)
    return g


def _label(text, hint=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    lab = Gtk.Label(label=text, xalign=0)
    box.pack_start(lab, False, False, 0)
    if hint:
        h = Gtk.Label(label=hint, xalign=0)
        h.get_style_context().add_class("hint")
        h.set_line_wrap(True)
        h.set_max_width_chars(48)
        box.pack_start(h, False, False, 0)
    return box


def _section(g, row, text):
    lab = Gtk.Label(label=text, xalign=0)
    lab.get_style_context().add_class("section")
    g.attach(lab, 0, row, 2, 1)
    return row + 1


def _scroll(child):
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_overlay_scrolling(False)   # Bildlaufleiste immer sichtbar
    sw.add(child)
    return sw


class SettingsDialog(Gtk.Dialog):
    def __init__(self, parent, config, page=None, add=False):
        super().__init__(title="Einstellungen", transient_for=parent, modal=True)
        self.parent_win = parent
        self.config = config
        self.set_default_size(640, 620)
        self.get_style_context().add_class("kamera-dialog")
        self.add_button("Schließen", Gtk.ResponseType.CLOSE)
        nb = Gtk.Notebook()
        nb.append_page(_scroll(self._general()), Gtk.Label(label="Allgemein"))
        self.cam_list = Gtk.ListBox()
        nb.append_page(self._list_page(self.cam_list, "Kamera hinzufügen", self._add_camera), Gtk.Label(label="Kameras"))
        self.hook_list = Gtk.ListBox()
        nb.append_page(self._list_page(self.hook_list, "Webhook hinzufügen", self._add_hook), Gtk.Label(label="Webhooks"))
        nb.append_page(_scroll(self._updates()), Gtk.Label(label="Updates"))
        self.get_content_area().pack_start(nb, True, True, 0)
        self._fill_cams()
        self._fill_hooks()
        self.show_all()
        pages = {"general": 0, "cameras": 1, "webhooks": 2, "updates": 3}
        if page in pages:
            nb.set_current_page(pages[page])
        if add:
            GLib.idle_add(lambda: (self._add_camera(), False)[1])

    # ---------------------------------------------------------------- Allgemein
    def _general(self):
        g = _grid()
        r = _section(g, 0, "Livebild")
        r = self._combo(g, r, "Livebild-Qualität", "liveStream", [("sub", "Flüssig (Sub-Stream)"), ("main", "HD (Main-Stream)")])
        r = self._combo(g, r, "Aufnahmen-Qualität", "recStream", [("sub", "Klein (Sub-Stream)"), ("main", "HD (Main-Stream)")])
        r = self._switch(g, r, "Übersicht mit Livebildern", "gridLive",
                         "Je Kamera ein Sub-Stream (stumm). Aus = Standbilder, spart Rechenleistung und Netz.")
        r = self._spin(g, r, "Übersicht ohne Livebild: Standbild alle … Sekunden", "gridSeconds", 1, 30)
        r = _section(g, r, "Bewegung & Klingel")
        r = self._combo(g, r, "Auslöser", "trigger", [("off", "Aus"), ("any", "Jede Bewegung"), ("person", "Nur Personen"),
                                                       ("person_vehicle", "Personen und Fahrzeuge")])
        r = self._switch(g, r, "Fenster bei Bewegung zeigen", "showOnMotion",
                         "Beim Klingeln kommt das Fenster immer nach vorne.")
        r = self._spin(g, r, "Bewegung gilt als beendet nach … Sekunden", "wakeSeconds", 5, 600)
        r = self._spin(g, r, "Abfrage alle … Millisekunden", "pollMs", 300, 10000, 100)
        r = self._switch(g, r, "Gong beim Klingeln", "chime")
        r = self._switch(g, r, "Vorschaubilder für Aufnahmen sammeln", "thumbnails",
                         "Bei Bewegung wird ein kleines Bild gespeichert (21 Tage).")
        r = _section(g, r, "Steuerung")
        r = self._combo(g, r, "Sprechen", "talkMode", [("hold", "Halten zum Sprechen"), ("toggle", "Antippen: ein/aus")])
        r = self._spin(g, r, "Schwenk-Geschwindigkeit", "ptzSpeed", 1, 64)
        r = self._spin(g, r, "Sirene … Sekunden", "sirenSeconds", 5, 120)
        r = _section(g, r, "Programm")
        r = self._switch(g, r, "Im Hintergrund weiterlaufen", "runInBackground",
                         "Fenster schließen versteckt es nur – Klingeln holt es zurück. Beenden mit Strg+Q.")
        r = self._switch(g, r, "Beim Anmelden starten", "autostart", "Startet versteckt im Hintergrund.")
        return g

    def _switch(self, g, r, text, key, hint=None):
        sw = Gtk.Switch(active=bool(self.config.get(key)), halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        sw.connect("notify::active", lambda w, _p: self.config.set(key, w.get_active()))
        lab = _label(text, hint)
        lab.set_hexpand(True)
        g.attach(lab, 0, r, 1, 1)
        g.attach(sw, 1, r, 1, 1)
        return r + 1

    def _spin(self, g, r, text, key, lo, hi, step=1):
        sp = Gtk.SpinButton.new_with_range(lo, hi, step)
        sp.set_value(self.config.get(key))
        sp.set_halign(Gtk.Align.END)
        sp.connect("value-changed", lambda w: self.config.set(key, int(w.get_value())))
        g.attach(_label(text), 0, r, 1, 1)
        g.attach(sp, 1, r, 1, 1)
        return r + 1

    def _combo(self, g, r, text, key, options):
        c = Gtk.ComboBoxText(halign=Gtk.Align.END)
        for k, v in options:
            c.append(k, v)
        c.set_active_id(self.config.get(key))
        c.connect("changed", lambda w: self.config.set(key, w.get_active_id()))
        g.attach(_label(text), 0, r, 1, 1)
        g.attach(c, 1, r, 1, 1)
        return r + 1

    # ---------------------------------------------------------------- Listen
    def _list_page(self, listbox, add_text, add_cb):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        box.pack_start(_scroll(listbox), True, True, 0)
        b = Gtk.Button(label=add_text)
        b.get_style_context().add_class("pill")
        b.get_style_context().add_class("primary")
        b.set_halign(Gtk.Align.START)
        b.connect("clicked", lambda *_: add_cb())
        box.pack_start(b, False, False, 0)
        return box

    def _row(self, listbox, icon, title, sub, on_edit, on_delete):
        row = Gtk.ListBoxRow()
        h = Gtk.Box(spacing=12)
        h.set_margin_start(8)
        h.set_margin_end(8)
        h.set_margin_top(6)
        h.set_margin_bottom(6)
        h.pack_start(icons.image(icon, 28, TEXT), False, False, 0)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        v.pack_start(Gtk.Label(label=title, xalign=0), False, False, 0)
        s = Gtk.Label(label=sub, xalign=0)
        s.get_style_context().add_class("hint")
        v.pack_start(s, False, False, 0)
        h.pack_start(v, True, True, 0)
        e = Gtk.Button(label="Bearbeiten")
        e.get_style_context().add_class("pill")
        e.connect("clicked", lambda *_: on_edit())
        d = Gtk.Button(label="Löschen")
        d.get_style_context().add_class("pill")
        d.connect("clicked", lambda *_: on_delete())
        h.pack_end(d, False, False, 0)
        h.pack_end(e, False, False, 0)
        row.add(h)
        listbox.add(row)

    def _fill_cams(self):
        for c in self.cam_list.get_children():
            self.cam_list.remove(c)
        for cam in self.config.cameras():
            sub = cam.get("host", "") + (" · Türklingel" if cam.get("doorbell") else "")
            self._row(self.cam_list, "doorbell" if cam.get("doorbell") else "videocam", cam_name(cam), sub,
                      lambda c=cam: self._edit_camera(c), lambda c=cam: self._delete_camera(c))
        if not self.config.cameras():
            self.cam_list.add(Gtk.Label(label="Noch keine Kamera"))
        self.cam_list.show_all()

    def _fill_hooks(self):
        for c in self.hook_list.get_children():
            self.hook_list.remove(c)
        cams = {c["id"]: cam_name(c) for c in self.config.cameras()}
        for h in self.config.webhooks():
            sub = "%s · %s" % (h.get("method", "GET"), cams.get(h.get("camId"), "alle Kameras"))
            self._row(self.hook_list, webhook.icon_name(h.get("icon")), h.get("name") or "Webhook", sub,
                      lambda x=h: self._edit_hook(x), lambda x=h: self._delete_hook(x))
        if not self.config.webhooks():
            self.hook_list.add(Gtk.Label(label="Noch keine Webhooks – z. B. Shelly-Relais fürs Garagentor"))
        self.hook_list.show_all()

    def _add_camera(self):
        cam = {"id": self.config.new_camera_id()}
        self._edit_camera(cam, new=True)

    def _edit_camera(self, cam, new=False):
        d = CameraDialog(self, cam, new)
        if d.run() == Gtk.ResponseType.OK:
            c = d.result()
            self.config.save_camera(c)
            if new:
                self.config.set("currentCam", c["id"])
        d.destroy()
        self._fill_cams()
        self._fill_hooks()

    def _delete_camera(self, cam):
        if confirm(self, "Kamera „%s“ löschen?" % cam_name(cam), "", "Löschen"):
            self.config.delete_camera(cam["id"])
            self._fill_cams()

    def _add_hook(self):
        self._edit_hook({"id": self.config.new_webhook_id()}, new=True)

    def _edit_hook(self, hook, new=False):
        d = WebhookDialog(self, hook, self.config.cameras())
        if d.run() == Gtk.ResponseType.OK:
            self.config.save_webhook(d.result())
        d.destroy()
        self._fill_hooks()

    def _delete_hook(self, hook):
        if confirm(self, "Webhook „%s“ löschen?" % (hook.get("name") or "Webhook"), "", "Löschen"):
            self.config.delete_webhook(hook["id"])
            self._fill_hooks()

    # ---------------------------------------------------------------- Updates
    def _updates(self):
        g = _grid()
        kind = updater.package_type()
        r = _section(g, 0, "Version")
        g.attach(_label("Installiert: %s" % VERSION,
                        {"deb": "Paket: .deb (apt)", "rpm": "Paket: .rpm (dnf/zypper)"}.get(
                            kind, "Nicht als Paket installiert – Updates von Hand")), 0, r, 2, 1)
        r += 1
        r = self._switch(g, r, "Automatisch nach Updates suchen", "autoUpdate",
                         "Einmal am Tag auf GitHub. Abhängigkeiten (GTK, GStreamer, Python) "
                         "aktualisiert weiterhin die Paketverwaltung der Distribution.")
        self.upd_label = Gtk.Label(label="", xalign=0)
        self.upd_label.set_line_wrap(True)
        g.attach(self.upd_label, 0, r, 2, 1)
        r += 1
        bx = Gtk.Box(spacing=8)
        chk = Gtk.Button(label="Jetzt prüfen")
        chk.get_style_context().add_class("pill")
        chk.connect("clicked", lambda *_: self._check())
        self.upd_install = Gtk.Button(label="Installieren")
        self.upd_install.get_style_context().add_class("pill")
        self.upd_install.get_style_context().add_class("primary")
        self.upd_install.set_no_show_all(True)
        self.upd_install.connect("clicked", lambda *_: install_update(self, self.upd_info))
        bx.pack_start(chk, False, False, 0)
        bx.pack_start(self.upd_install, False, False, 0)
        g.attach(bx, 0, r, 2, 1)
        self.upd_info = None
        return g

    def _check(self):
        self.upd_label.set_text("Suche …")
        self.upd_install.hide()

        def done(inf, err):
            if err:
                self.upd_label.set_text("Prüfung fehlgeschlagen: %s" % err)
                return
            self.upd_info = inf
            if inf is None:
                self.upd_label.set_text("Aktuell – keine neuere Version.")
            elif not inf.get("url"):
                self.upd_label.set_text("Version %s ist verfügbar, aber ohne Paket für dieses System." % inf["version"])
            else:
                self.upd_label.set_text("Version %s ist verfügbar (%s, %.1f MB)." % (
                    inf["version"], inf["name"], (inf.get("size") or 0) / 1e6))
                self.upd_install.show()
        run_bg(updater.check, done)


def install_update(parent, inf):
    """Herunterladen (Fortschritt), über apt/dnf installieren (Passwortabfrage via polkit), neu starten."""
    if not inf or not inf.get("url"):
        return
    d = Gtk.Dialog(title="Update", transient_for=parent, modal=True)
    d.get_style_context().add_class("kamera-dialog")
    box = d.get_content_area()
    box.set_spacing(10)
    box.set_margin_start(16)
    box.set_margin_end(16)
    box.set_margin_top(16)
    box.set_margin_bottom(16)
    lab = Gtk.Label(label="Lade Version %s …" % inf["version"], xalign=0)
    bar = Gtk.ProgressBar()
    box.pack_start(lab, False, False, 0)
    box.pack_start(bar, False, False, 0)
    d.add_button("Schließen", Gtk.ResponseType.CLOSE)
    d.set_default_size(420, -1)
    d.show_all()

    def progress(done, total):
        if total:
            GLib.idle_add(bar.set_fraction, done / float(total))

    def work():
        path = updater.download(inf, progress)
        GLib.idle_add(lab.set_text, "Installiere – bitte Passwort eingeben …")
        GLib.idle_add(bar.pulse)
        return updater.install(path)

    def finished(res, err):
        if err:
            lab.set_text("Update fehlgeschlagen: %s" % err)
            return
        ok, out = res
        if not ok:
            lab.set_text("Installation abgebrochen oder fehlgeschlagen.\n" + out[-400:])
            return
        bar.set_fraction(1.0)
        lab.set_text("Version %s installiert." % inf["version"])
        if confirm(d, "Update installiert", "Jetzt neu starten?", "Neu starten"):
            restart()
    run_bg(work, finished)
    d.run()
    d.destroy()


def restart():
    exe = shutil.which("reolink-kamera")
    from gi.repository import Gio
    app = Gio.Application.get_default()
    if app is not None:
        try:
            app.quit_all()
        except AttributeError:
            app.quit()
    if exe:
        os.execv(exe, [exe])
    else:
        os.execv(sys.executable, [sys.executable, "-m", "reolink_kamera"])


class CameraDialog(Gtk.Dialog):
    def __init__(self, parent, cam, new):
        super().__init__(title="Neue Kamera" if new else "Kamera bearbeiten", transient_for=parent, modal=True)
        self.cam = dict(cam)
        self.set_default_size(560, 640)
        self.get_style_context().add_class("kamera-dialog")
        self.add_button("Abbrechen", Gtk.ResponseType.CANCEL)
        self.ok = self.add_button("Speichern", Gtk.ResponseType.OK)
        self.ok.get_style_context().add_class("primary")
        g = _grid()
        r = _section(g, 0, "Verbindung")
        self.e_name = self._entry(g, r, "Name", cam.get("name", "")); r += 1
        self.e_host = self._entry(g, r, "IP-Adresse / Hostname", cam.get("host", "")); r += 1
        self.e_user = self._entry(g, r, "Benutzer", cam.get("user", "admin")); r += 1
        pw = Gtk.Box(spacing=4)
        self.e_pass = Gtk.Entry(text=cam.get("password", ""), visibility=False, hexpand=True)
        self.e_pass.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        eye = Gtk.ToggleButton()
        eye.set_image(icons.image("visibility", 20, TEXT))
        eye.set_tooltip_text("Passwort anzeigen")

        def toggle(b):
            self.e_pass.set_visibility(b.get_active())
            b.set_image(icons.image("visibility_off" if b.get_active() else "visibility", 20, TEXT))
        eye.connect("toggled", toggle)
        pw.pack_start(self.e_pass, True, True, 0)
        pw.pack_start(eye, False, False, 0)
        g.attach(_label("Passwort"), 0, r, 1, 1)
        g.attach(pw, 1, r, 1, 1)
        r += 1
        self.s_https = self._check(g, r, "HTTPS verwenden", cam.get("https", True)); r += 1
        self.p_http = self._num(g, r, "HTTP(S)-Port (0 = Standard)", cam.get("httpPort", 0), 0, 65535); r += 1
        self.p_rtsp = self._num(g, r, "RTSP-Port", cam.get("rtspPort", 554), 1, 65535); r += 1
        self.e_path = self._entry(g, r, "Eigener RTSP-Pfad (optional)", cam.get("rtspPath", ""),
                                  "leer = automatisch (Preview_01_sub …)"); r += 1
        test = Gtk.Button(label="Verbindung testen")
        test.get_style_context().add_class("pill")
        test.connect("clicked", lambda *_: self._test())
        self.test_label = Gtk.Label(label="", xalign=0)
        self.test_label.set_line_wrap(True)
        g.attach(test, 0, r, 1, 1)
        g.attach(self.test_label, 1, r, 1, 1)
        r += 1
        r = _section(g, r, "Funktionen")
        self.s_doorbell = self._check(g, r, "Türklingel (Klingeln erkennen, Anruf-Bildschirm)", cam.get("doorbell", False)); r += 1
        self.s_wake = self._check(g, r, "Bewegung dieser Kamera melden", cam.get("wake", True)); r += 1
        r = _section(g, r, "Türschloss (Webhook, z. B. Shelly)")
        self.e_lock = self._entry(g, r, "URL", cam.get("lockUrl", ""),
                                  "z. B. http://192.168.1.50/relay/0?turn=on&timer=3 – Benutzer:Passwort@ möglich"); r += 1
        self.c_method = Gtk.ComboBoxText()
        for m in ("GET", "POST"):
            self.c_method.append(m, m)
        self.c_method.set_active_id(cam.get("lockMethod", "GET"))
        g.attach(_label("Methode"), 0, r, 1, 1)
        g.attach(self.c_method, 1, r, 1, 1)
        r += 1
        self.e_body = self._entry(g, r, "Inhalt (bei POST)", cam.get("lockBody", "")); r += 1
        self.s_confirm = self._check(g, r, "Vor dem Öffnen nachfragen", cam.get("lockConfirm", True)); r += 1
        self.get_content_area().pack_start(_scroll(g), True, True, 0)
        self.show_all()

    def _entry(self, g, r, text, value, hint=None):
        e = Gtk.Entry(text=value or "", hexpand=True)
        g.attach(_label(text, hint), 0, r, 1, 1)
        g.attach(e, 1, r, 1, 1)
        return e

    def _check(self, g, r, text, value):
        c = Gtk.CheckButton(label=text, active=bool(value))
        g.attach(c, 0, r, 2, 1)
        return c

    def _num(self, g, r, text, value, lo, hi):
        s = Gtk.SpinButton.new_with_range(lo, hi, 1)
        s.set_value(int(value or 0))
        g.attach(_label(text), 0, r, 1, 1)
        g.attach(s, 1, r, 1, 1)
        return s

    def result(self):
        c = dict(self.cam)
        c.update({
            "name": self.e_name.get_text().strip() or "Kamera",
            "host": self.e_host.get_text().strip(),
            "user": self.e_user.get_text().strip() or "admin",
            "password": self.e_pass.get_text(),
            "https": self.s_https.get_active(),
            "httpPort": int(self.p_http.get_value()),
            "rtspPort": int(self.p_rtsp.get_value()),
            "rtspPath": self.e_path.get_text().strip(),
            "doorbell": self.s_doorbell.get_active(),
            "wake": self.s_wake.get_active(),
            "lockUrl": self.e_lock.get_text().strip(),
            "lockMethod": self.c_method.get_active_id() or "GET",
            "lockBody": self.e_body.get_text(),
            "lockConfirm": self.s_confirm.get_active(),
        })
        return c

    def _test(self):
        c = self.result()
        if not c["host"]:
            self.test_label.set_text("Bitte IP-Adresse eingeben")
            return
        self.test_label.set_text("Teste …")

        def work():
            api = ReolinkApi(c)
            api.login()
            name, model = "", ""
            try:
                name = api.device_name()
            except (ApiError, IOError, KeyError, ValueError):
                pass
            try:
                model = api.model()
            except (ApiError, IOError, KeyError, ValueError):
                pass
            return name, model

        def done(res, err):
            if err:
                self.test_label.set_text("Fehlgeschlagen: %s" % err)
                return
            name, model = res
            self.test_label.set_text("Verbunden ✓ %s %s" % (model or "", ("„%s“" % name) if name else ""))
            if name and self.e_name.get_text().strip() in ("", "Kamera"):
                self.e_name.set_text(name)
            if model and "doorbell" in model.lower():
                self.s_doorbell.set_active(True)
        run_bg(work, done)


class WebhookDialog(Gtk.Dialog):
    def __init__(self, parent, hook, cams):
        super().__init__(title="Webhook", transient_for=parent, modal=True)
        self.hook = dict(hook)
        self.set_default_size(520, 520)
        self.get_style_context().add_class("kamera-dialog")
        self.add_button("Abbrechen", Gtk.ResponseType.CANCEL)
        self.add_button("Speichern", Gtk.ResponseType.OK).get_style_context().add_class("primary")
        g = _grid()
        r = 0
        self.e_name = Gtk.Entry(text=hook.get("name", ""), hexpand=True)
        g.attach(_label("Name"), 0, r, 1, 1)
        g.attach(self.e_name, 1, r, 1, 1)
        r += 1
        g.attach(_label("Symbol"), 0, r, 1, 1)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.SINGLE, max_children_per_line=6, homogeneous=True)
        self.icon_keys = [k for k, _ in webhook.ICONS]
        for k, lab in webhook.ICONS:
            img = icons.image(webhook.icon_name(k), 28, TEXT)
            img.set_tooltip_text(lab)
            img.set_margin_top(6)
            img.set_margin_bottom(6)
            flow.add(img)
        cur = hook.get("icon", "power")
        idx = self.icon_keys.index(cur) if cur in self.icon_keys else self.icon_keys.index("power")
        flow.select_child(flow.get_child_at_index(idx))
        self.flow = flow
        g.attach(flow, 1, r, 1, 1)
        r += 1
        self.e_url = Gtk.Entry(text=hook.get("url", ""), hexpand=True)
        g.attach(_label("URL", "http://benutzer:passwort@192.168.1.60/relay/0?turn=toggle"), 0, r, 1, 1)
        g.attach(self.e_url, 1, r, 1, 1)
        r += 1
        self.c_method = Gtk.ComboBoxText()
        for m in ("GET", "POST"):
            self.c_method.append(m, m)
        self.c_method.set_active_id(hook.get("method", "GET"))
        g.attach(_label("Methode"), 0, r, 1, 1)
        g.attach(self.c_method, 1, r, 1, 1)
        r += 1
        self.e_body = Gtk.Entry(text=hook.get("body", ""), hexpand=True)
        g.attach(_label("Inhalt (bei POST)"), 0, r, 1, 1)
        g.attach(self.e_body, 1, r, 1, 1)
        r += 1
        self.c_cam = Gtk.ComboBoxText()
        self.c_cam.append("", "Alle Kameras")
        for c in cams:
            self.c_cam.append(c["id"], cam_name(c))
        self.c_cam.set_active_id(hook.get("camId", ""))
        g.attach(_label("Zeigen bei"), 0, r, 1, 1)
        g.attach(self.c_cam, 1, r, 1, 1)
        r += 1
        self.s_confirm = Gtk.CheckButton(label="Vor dem Ausführen nachfragen", active=bool(hook.get("confirm", False)))
        g.attach(self.s_confirm, 0, r, 2, 1)
        r += 1
        test = Gtk.Button(label="Jetzt ausführen (Test)")
        test.get_style_context().add_class("pill")
        self.test_label = Gtk.Label(label="", xalign=0)
        test.connect("clicked", lambda *_: self._test())
        g.attach(test, 0, r, 1, 1)
        g.attach(self.test_label, 1, r, 1, 1)
        self.get_content_area().pack_start(_scroll(g), True, True, 0)
        self.show_all()

    def result(self):
        h = dict(self.hook)
        sel = self.flow.get_selected_children()
        h.update({
            "name": self.e_name.get_text().strip() or "Webhook",
            "icon": self.icon_keys[sel[0].get_index()] if sel else "power",
            "url": self.e_url.get_text().strip(),
            "method": self.c_method.get_active_id() or "GET",
            "body": self.e_body.get_text(),
            "camId": self.c_cam.get_active_id() or "",
            "confirm": self.s_confirm.get_active(),
        })
        return h

    def _test(self):
        h = self.result()
        if not h["url"]:
            return
        self.test_label.set_text("…")
        run_bg(webhook.call, lambda code, err: self.test_label.set_text(
            "Fehler: %s" % err if err else webhook.describe(code)), h["url"], h["method"], h["body"])
