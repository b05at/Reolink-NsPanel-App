"""Einstellungen, Kameras und Webhooks – gespeichert als JSON unter ~/.config/reolink-kamera/."""
import json
import os
import threading

APP_ID = "at.reolinkpanel.Kamera"
CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "reolink-kamera")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "reolink-kamera")
DATA_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "reolink-kamera")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS = {
    "liveStream": "sub",        # sub | main
    "recStream": "sub",
    "muted": True,
    "trigger": "any",           # off | any | person | person_vehicle
    "wakeSeconds": 60,
    "pollMs": 1000,
    "chime": True,
    "thumbnails": True,
    "showOnMotion": False,      # Fenster bei Bewegung nach vorne holen (Klingeln immer)
    "runInBackground": True,
    "autostart": False,         # beim Anmelden im Hintergrund starten    # Fenster schließen = im Hintergrund weiter überwachen
    "talkMode": "hold",         # hold | toggle
    "ptzSpeed": 32,
    "sirenSeconds": 30,
    "gridLive": True,          # Übersicht mit Livebildern (je Kamera ein Sub-Stream)
    "gridSeconds": 2,
    "autoUpdate": True,
    "lastUpdateCheck": 0,
    "updateVersion": "",
    "viewMode": "single",
    "currentCam": "",
}

CAM_DEFAULTS = {
    "id": "", "name": "Kamera", "host": "", "user": "admin", "password": "",
    "https": True, "httpPort": 0, "rtspPort": 554, "rtspPath": "",
    "doorbell": False, "wake": True,
    "lockUrl": "", "lockMethod": "GET", "lockBody": "", "lockConfirm": True,
}

HOOK_DEFAULTS = {
    "id": "", "name": "Webhook", "icon": "power", "url": "", "method": "GET",
    "body": "", "confirm": False, "camId": "",
}


class Config:
    """Thread-sichere Konfiguration. Änderungen werden sofort gespeichert."""

    def __init__(self, path=CONFIG_FILE):
        self.path = path
        self._lock = threading.RLock()
        self.data = {"settings": dict(DEFAULTS), "cameras": [], "webhooks": [], "rtspOk": {}}
        self.load()

    def load(self):
        with self._lock:
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError):
                return
            settings = dict(DEFAULTS)
            settings.update(raw.get("settings", {}))
            self.data = {
                "settings": settings,
                "cameras": [dict(CAM_DEFAULTS, **c) for c in raw.get("cameras", [])],
                "webhooks": [dict(HOOK_DEFAULTS, **w) for w in raw.get("webhooks", [])],
                "rtspOk": raw.get("rtspOk", {}),
            }

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.chmod(tmp, 0o600)   # enthält Kamera-Passwörter
            os.replace(tmp, self.path)

    # ---- Einstellungen
    def get(self, key):
        with self._lock:
            return self.data["settings"].get(key, DEFAULTS.get(key))

    def set(self, key, value):
        with self._lock:
            self.data["settings"][key] = value
            self.save()

    # ---- Kameras
    def cameras(self):
        with self._lock:
            return [dict(c) for c in self.data["cameras"]]

    def camera(self, cam_id):
        for c in self.cameras():
            if c["id"] == cam_id:
                return c
        return None

    def current(self):
        cams = self.cameras()
        if not cams:
            return None
        cur = self.get("currentCam")
        for c in cams:
            if c["id"] == cur:
                return c
        return cams[0]

    def save_camera(self, cam):
        with self._lock:
            cams = self.data["cameras"]
            for i, c in enumerate(cams):
                if c["id"] == cam["id"]:
                    cams[i] = dict(cam)
                    break
            else:
                cams.append(dict(cam))
            self.save()

    def delete_camera(self, cam_id):
        with self._lock:
            self.data["cameras"] = [c for c in self.data["cameras"] if c["id"] != cam_id]
            self.save()

    def new_camera_id(self):
        n = 0
        for c in self.cameras():
            try:
                n = max(n, int(c["id"][1:]))
            except ValueError:
                pass
        return "c%d" % (n + 1)

    # ---- Webhooks
    def webhooks(self):
        with self._lock:
            return [dict(w) for w in self.data["webhooks"]]

    def save_webhook(self, hook):
        with self._lock:
            hooks = self.data["webhooks"]
            for i, w in enumerate(hooks):
                if w["id"] == hook["id"]:
                    hooks[i] = dict(hook)
                    break
            else:
                hooks.append(dict(hook))
            self.save()

    def delete_webhook(self, hook_id):
        with self._lock:
            self.data["webhooks"] = [w for w in self.data["webhooks"] if w["id"] != hook_id]
            self.save()

    def new_webhook_id(self):
        n = 0
        for w in self.webhooks():
            try:
                n = max(n, int(w["id"][1:]))
            except ValueError:
                pass
        return "w%d" % (n + 1)

    # ---- funktionierende RTSP-Variante je Kamera
    def rtsp_ok(self, cam_id):
        with self._lock:
            return self.data["rtspOk"].get(cam_id)

    def set_rtsp_ok(self, cam_id, key):
        with self._lock:
            if self.data["rtspOk"].get(cam_id) != key:
                self.data["rtspOk"][cam_id] = key
                self.save()


def cam_name(cam):
    return (cam.get("name") or "").strip() or cam.get("host", "Kamera")


def cam_has_lock(cam):
    return bool((cam.get("lockUrl") or "").strip())
