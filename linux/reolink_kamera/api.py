"""Schlanker Client für die Reolink HTTP-API (/cgi-bin/api.cgi) – Gegenstück zu ReolinkApi.java."""
import datetime
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# Reolink-Kameras haben ein selbstsigniertes Zertifikat; im eigenen LAN wird es akzeptiert.
_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE


class ApiError(Exception):
    def __init__(self, rsp_code, msg):
        super().__init__(msg)
        self.rsp_code = rsp_code


class Recording:
    __slots__ = ("name", "start", "end", "size")

    def __init__(self, name, start, end, size):
        self.name, self.start, self.end, self.size = name, start, end, size


def enc(s):
    return urllib.parse.quote(s or "", safe="")


class ReolinkApi:
    def __init__(self, cam):
        self.host = (cam.get("host") or "").strip()
        self.user = (cam.get("user") or "").strip()
        self.password = cam.get("password") or ""
        self.https = bool(cam.get("https", True))
        self.port = int(cam.get("httpPort") or 0)
        self.rtsp_port = int(cam.get("rtspPort") or 554)
        self.rtsp_path = (cam.get("rtspPath") or "").strip()
        self._token = None
        self._token_until = 0
        self._lock = threading.Lock()
        self.ai_supported = True

    # ------------------------------------------------------------ RTSP
    def rtsp_url(self, stream):
        path = self.rtsp_path or ("Preview_01_" + stream)
        return self.rtsp_custom(path)

    def rtsp_custom(self, path_or_url):
        p = path_or_url.strip()
        if p.lower().startswith("rtsp://"):
            rest = p[7:]
            if "@" in rest.split("/")[0]:
                return p
            return "rtsp://%s:%s@%s" % (enc(self.user), enc(self.password), rest)
        p = p.lstrip("/")
        return "rtsp://%s:%s@%s:%d/%s" % (enc(self.user), enc(self.password), self.host, self.rtsp_port, p)

    # ------------------------------------------------------------ Basis
    def _base(self):
        scheme = "https" if self.https else "http"
        port = (":%d" % self.port) if self.port > 0 else ""
        return "%s://%s%s/cgi-bin/api.cgi" % (scheme, self.host, port)

    def _open(self, url, data=None, timeout=10):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
        return urllib.request.urlopen(req, timeout=timeout, context=_SSL)

    @staticmethod
    def _parse(text):
        try:
            o = json.loads(text)[0]
        except (ValueError, IndexError, KeyError, TypeError):
            raise IOError("Ungültige Antwort der Kamera")
        if o.get("code", -1) != 0:
            err = o.get("error") or {}
            rsp = err.get("rspCode", -1)
            raise ApiError(rsp, "%s (%s)" % (err.get("detail", "Fehler"), rsp))
        return o

    def _post(self, cmd, token, param):
        url = self._base() + "?cmd=" + cmd + ("&token=" + token if token else "")
        body = json.dumps([{"cmd": cmd, "action": 0, "param": param or {}}]).encode()
        try:
            with self._open(url, body) as r:
                text = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            if not text.strip():
                raise IOError("HTTP %d" % e.code)
        except (urllib.error.URLError, OSError) as e:
            raise IOError(str(getattr(e, "reason", e)))
        return self._parse(text)

    def login(self):
        with self._lock:
            r = self._post("Login", None, {"User": {"Version": "0", "userName": self.user, "password": self.password}})
            t = r["value"]["Token"]
            self._token = t["name"]
            lease = int(t.get("leaseTime", 3600))
            self._token_until = time.time() + max(60, lease - 60)

    def _tok(self):
        if not self._token or time.time() > self._token_until:
            self.login()
        return self._token

    def call(self, cmd, param=None):
        try:
            return self._post(cmd, self._tok(), param)
        except ApiError as e:
            if e.rsp_code == -6:   # "please login first"
                self._token = None
                return self._post(cmd, self._tok(), param)
            raise

    @staticmethod
    def _ch():
        return {"channel": 0}

    # ------------------------------------------------------------ Infos
    def dev_info(self):
        return (self.call("GetDevInfo", self._ch()).get("value") or {}).get("DevInfo") or {}

    def device_name(self):
        d = self.dev_info()
        model, name = d.get("model", "Reolink"), d.get("name", "")
        return model if not name or name == model else "%s – %s" % (model, name)

    def model(self):
        return self.dev_info().get("model", "")

    def rtsp_settings(self):
        n = (self.call("GetNetPort", self._ch()).get("value") or {}).get("NetPort") or {}
        return int(n.get("rtspEnable", -1)), int(n.get("rtspPort", 554))

    # ------------------------------------------------------------ Ereignisse
    def md_state(self):
        return (self.call("GetMdState", self._ch()).get("value") or {}).get("state", 0) == 1

    def is_motion(self, trigger, md):
        if trigger != "any" and self.ai_supported:
            try:
                v = self.call("GetAiState", self._ch()).get("value") or {}
                person = (v.get("people") or {}).get("alarm_state", 0) == 1
                if trigger == "person":
                    return person
                return person or (v.get("vehicle") or {}).get("alarm_state", 0) == 1
            except ApiError:
                self.ai_supported = False
        return md

    def events(self):
        """GetEvents (neuere Firmware, Video Doorbell): (md, visitor, visitor_supported)."""
        v = self.call("GetEvents", self._ch()).get("value") or {}
        md = (v.get("md") or {}).get("alarm_state", 0) == 1
        vis = v.get("visitor")
        return md, bool(vis and vis.get("alarm_state", 0) == 1), vis is not None

    # ------------------------------------------------------------ Bild
    def snap(self, width=640, height=360):
        for attempt in range(2):
            url = "%s?cmd=Snap&channel=0&rs=%x&width=%d&height=%d&token=%s" % (
                self._base(), int(time.time() * 1e6), width, height, self._tok())
            try:
                with self._open(url, timeout=15) as r:
                    data = r.read()
            except urllib.error.HTTPError as e:
                data = e.read()
            except (urllib.error.URLError, OSError) as e:
                raise IOError(str(getattr(e, "reason", e)))
            if data[:2] == b"\xff\xd8":
                return data
            try:
                self._parse(data.decode("utf-8", "replace"))
            except ApiError as e:
                if e.rsp_code == -6 and attempt == 0:
                    self._token = None
                    continue
                raise
            raise IOError("Kein Bild erhalten")
        raise IOError("Kein Bild erhalten")

    # ------------------------------------------------------------ Steuerung
    def siren(self, on):
        try:
            self.call("AudioAlarmPlay", {"channel": 0, "alarm_mode": "manul", "manual_switch": 1 if on else 0})
        except ApiError:
            if not on:
                raise
            self.call("AudioAlarmPlay", {"channel": 0, "alarm_mode": "times", "times": 1})

    def has_siren(self):
        for cmd in ("GetAudioAlarmV20", "GetAudioAlarm"):
            try:
                self.call(cmd, self._ch())
                return True
            except ApiError:
                pass
        return False

    def white_led(self):
        w = (self.call("GetWhiteLed", self._ch()).get("value") or {}).get("WhiteLed") or {}
        return w.get("state", 0) == 1

    def set_white_led(self, on):
        self.call("SetWhiteLed", {"WhiteLed": {"channel": 0, "state": 1 if on else 0}})

    def ptz(self, op, speed=32):
        p = {"channel": 0, "op": op}
        if op != "Stop":
            p["speed"] = max(1, min(64, int(speed)))
        self.call("PtzCtrl", p)

    # ------------------------------------------------------------ Aufnahmen
    @staticmethod
    def _tjson(dt):
        return {"year": dt.year, "mon": dt.month, "day": dt.day, "hour": dt.hour, "min": dt.minute, "sec": dt.second}

    @staticmethod
    def _fjson(o):
        if not o:
            return 0
        try:
            dt = datetime.datetime(o["year"], o["mon"], o["day"], o["hour"], o["min"], o["sec"])
            return time.mktime(dt.timetuple())
        except (KeyError, ValueError, TypeError):
            return 0

    def search(self, day, stream):
        """Alle Aufnahmen eines Tages (datetime.date), neueste zuerst."""
        found = {}
        for h in range(0, 24, 4):
            s = datetime.datetime(day.year, day.month, day.day, h, 0, 0)
            e = s + datetime.timedelta(hours=4, seconds=-1)
            v = self.call("Search", {"Search": {"channel": 0, "onlyStatus": 0, "streamType": stream,
                                                "StartTime": self._tjson(s), "EndTime": self._tjson(e)}}).get("value") or {}
            for f in (v.get("SearchResult") or {}).get("File") or []:
                r = Recording(f.get("name"), self._fjson(f.get("StartTime")), self._fjson(f.get("EndTime")), int(f.get("size", 0)))
                if r.name:
                    found[r.name] = r
        return sorted(found.values(), key=lambda r: r.start, reverse=True)

    def download(self, rec, out_path, progress=None):
        """Lädt eine Aufnahme; progress(done, total) -> False bricht ab."""
        fname = rec.name.rsplit("/", 1)[-1]
        tmp = out_path + ".part"
        for attempt in range(2):
            url = "%s?cmd=Download&source=%s&output=%s&token=%s" % (self._base(), enc(rec.name), enc(fname), self._tok())
            try:
                r = self._open(url, timeout=30)
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                try:
                    self._parse(text)
                except ApiError as ae:
                    if ae.rsp_code == -6 and attempt == 0:
                        self._token = None
                        continue
                    raise
                raise IOError("Download fehlgeschlagen (HTTP %d)" % e.code)
            except (urllib.error.URLError, OSError) as e:
                raise IOError(str(getattr(e, "reason", e)))
            with r:
                ctype = r.headers.get("Content-Type", "")
                if "json" in ctype or "text" in ctype:
                    self._parse(r.read().decode("utf-8", "replace"))
                    raise IOError("Download fehlgeschlagen")
                total = int(r.headers.get("Content-Length") or rec.size or 0)
                done = 0
                try:
                    with open(tmp, "wb") as f:
                        while True:
                            chunk = r.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            if progress and progress(done, total) is False:
                                raise IOError("Abgebrochen")
                    os.replace(tmp, out_path)
                    return
                finally:
                    if os.path.exists(tmp):
                        os.remove(tmp)
        raise IOError("Download fehlgeschlagen")

