"""Hintergrund-Überwachung aller Kameras: Bewegung, Klingeln, Vorschaubilder – Gegenstück zu MotionService.java."""
import threading
import time

from . import thumbs
from .api import ApiError, ReolinkApi
from .config import cam_name


class Monitor:
    """Ruft on_event(active, cam_id, ring) und on_status(text) aus dem Überwachungs-Thread auf."""

    def __init__(self, config, on_event, on_status):
        self.config = config
        self.on_event = on_event
        self.on_status = on_status
        self.active = False
        self.active_cam = None
        self.active_ring = False
        self._last_event = 0
        self._states = {}
        self._running = False
        self._reload = False
        self._thread = None
        self._thumb_lock = threading.Lock()

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="kamera-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def reload(self):
        self._reload = True

    def _sync(self, cams):
        reload, self._reload = self._reload, False
        keep = {}
        for cam in cams:
            sig = repr(sorted(cam.items()))
            st = self._states.get(cam["id"])
            if st is None or reload or st["sig"] != sig:
                st = {"cam": cam, "sig": sig, "api": ReolinkApi(cam), "md": False, "visitor": False,
                      "events_unsupported": False, "thumb_at": 0, "next_try": 0, "error": None}
            keep[cam["id"]] = st
        self._states = keep

    def _loop(self):
        while self._running:
            try:
                cams = self.config.cameras()
                if not cams:
                    self.on_status("Keine Kamera eingerichtet")
                    self._handle_end()
                    time.sleep(5)
                    continue
                self._sync(cams)
                now = time.time()
                ok = off = 0
                for cam in cams:
                    st = self._states[cam["id"]]
                    if now < st["next_try"]:
                        if st["error"]:
                            off += 1
                        continue
                    try:
                        self._poll(st)
                        st["error"] = None
                        ok += 1
                    except (IOError, OSError, ApiError, KeyError, ValueError) as e:
                        st["error"] = "%s: %s" % (cam_name(cam), e)
                        st["next_try"] = time.time() + 5
                        st["md"] = st["visitor"] = False
                        off += 1
                self._handle_end()
                if self.active:
                    c = self.config.camera(self.active_cam)
                    self.on_status(("Es hat geläutet" if self.active_ring else "Bewegung") + (": " + cam_name(c) if c else ""))
                elif off and not ok:
                    self.on_status("Kamera nicht erreichbar")
                elif off:
                    self.on_status("Aktiv – %d Kamera(s) nicht erreichbar" % off)
                else:
                    self.on_status("Überwachung aktiv")
                time.sleep(max(0.3, self.config.get("pollMs") / 1000.0))
            except Exception as e:   # noqa: BLE001 – Überwachung darf nie stehen bleiben
                self.on_status("Fehler: %s" % e)
                time.sleep(5)

    def _poll(self, st):
        cam, api = st["cam"], st["api"]
        trigger = self.config.get("trigger")
        wake = trigger != "off" and cam.get("wake", True)
        want_thumbs = self.config.get("thumbnails")
        if not wake and not want_thumbs and not cam.get("doorbell"):
            return
        visitor = False
        if cam.get("doorbell") and not st["events_unsupported"]:
            try:
                md, visitor, supported = api.events()
                if not supported:
                    st["events_unsupported"] = True
            except ApiError:
                st["events_unsupported"] = True   # ältere Firmware: nur Bewegung
                md = api.md_state()
        else:
            md = api.md_state()
        if md and not st["md"] and want_thumbs:
            self._thumbnail(st)
        st["md"] = md
        ring = visitor and not st["visitor"]
        st["visitor"] = visitor
        if ring:
            self._event(cam, True)
        if wake and api.is_motion(trigger, md):
            self._event(cam, False)

    def _event(self, cam, ring):
        self._last_event = time.time()
        is_new = not self.active
        take_over = ring or is_new or (not self.active_ring and cam["id"] != self.active_cam)
        if not take_over:
            return
        self.active, self.active_cam, self.active_ring = True, cam["id"], ring
        self.on_event(True, cam["id"], ring)

    def _handle_end(self):
        if self.active and time.time() - self._last_event > max(5, self.config.get("wakeSeconds")):
            cid = self.active_cam
            self.active = self.active_ring = False
            self.on_event(False, cid, False)

    def _thumbnail(self, st):
        now = time.time()
        if now - st["thumb_at"] < 20:
            return
        st["thumb_at"] = now
        api, cid = st["api"], st["cam"]["id"]

        def run():
            with self._thumb_lock:
                try:
                    thumbs.save_snapshot(cid, now, api.snap(thumbs.WIDTH, thumbs.HEIGHT))
                except Exception:   # noqa: BLE001 – optional
                    pass
        threading.Thread(target=run, daemon=True).start()
