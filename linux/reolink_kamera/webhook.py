"""Webhooks (Türschloss, eigene Knöpfe) aufrufen – Gegenstück zu Webhook.java."""
import base64
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE   # Geräte im LAN mit eigenem Zertifikat

ICONS = [  # Schlüssel, Anzeige
    ("lock_open", "Schloss offen"), ("lock", "Schloss"), ("door", "Tür"), ("garage", "Auto/Garage"),
    ("home", "Haus"), ("light", "Licht"), ("power", "Ein/Aus"), ("bolt", "Blitz"), ("bell", "Glocke"),
    ("water", "Wasser"), ("star", "Stern"), ("siren", "Lautsprecher"),
]


def call(raw_url, method="GET", body=""):
    """Ruft die URL auf; Benutzer:Passwort in der URL wird als Basic-Auth gesendet. Liefert den HTTP-Status."""
    url = raw_url.strip()
    if not re.match(r"(?i)^https?://", url):
        url = "http://" + url
    parts = urllib.parse.urlsplit(url)
    headers = {"User-Agent": "Kamera-Linux"}
    if parts.username is not None:
        cred = "%s:%s" % (urllib.parse.unquote(parts.username), urllib.parse.unquote(parts.password or ""))
        headers["Authorization"] = "Basic " + base64.b64encode(cred.encode("utf-8")).decode("ascii")
        netloc = parts.hostname + (":%d" % parts.port if parts.port else "")
        url = urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    data = None
    if method.upper() == "POST":
        data = (body or "").encode("utf-8")
        headers["Content-Type"] = "application/json" if (body or "").strip().startswith("{") else "text/plain; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=10, context=_SSL) as r:
            r.read()
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def describe(code):
    if 200 <= code < 300:
        return "ausgeführt"
    if code in (401, 403):
        return "Zugriff verweigert (HTTP %d) – Benutzer/Passwort prüfen" % code
    if code == 404:
        return "Adresse nicht gefunden (HTTP 404)"
    return "Antwort HTTP %d" % code


_ICON_MAP = {"garage": "car", "bell": "doorbell"}


def icon_name(key):
    """Schlüssel des Webhook-Symbols → Name in icons.PATHS."""
    from .icons import PATHS
    n = _ICON_MAP.get(key, key)
    return n if n in PATHS else "power"
