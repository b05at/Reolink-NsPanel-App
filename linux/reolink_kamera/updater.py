"""Updates aus den GitHub-Releases: lädt das passende .deb/.rpm und installiert es über den Paketmanager
(apt/dnf/zypper via pkexec). Abhängigkeiten aktualisiert weiterhin die Distribution."""
import json
import os
import re
import shutil
import subprocess
import urllib.request

from .config import CACHE_DIR
from .version import VERSION

REPO = "b05at/Reolink-NsPanel-App"
PACKAGE = "reolink-kamera"


def _parts(v):
    v = re.sub(r"-build\d+$", "", v.lstrip("vV"))
    out = []
    for p in re.split(r"[.\-+]", v):
        m = re.match(r"\d+", p)
        out.append(int(m.group(0)) if m else 0)
    return out


def is_newer(remote, local):
    a, b = _parts(remote), _parts(local)
    n = max(len(a), len(b))
    a += [0] * (n - len(a))
    b += [0] * (n - len(b))
    return a > b


def package_type():
    """'deb', 'rpm' oder None (z. B. aus dem Quellcode gestartet)."""
    if shutil.which("dpkg-query"):
        try:
            if subprocess.run(["dpkg-query", "-W", PACKAGE], capture_output=True, timeout=10).returncode == 0:
                return "deb"
        except (OSError, subprocess.SubprocessError):
            pass
    if shutil.which("rpm"):
        try:
            if subprocess.run(["rpm", "-q", PACKAGE], capture_output=True, timeout=10).returncode == 0:
                return "rpm"
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def check():
    """Neuere Version als dict(version, url, size, notes) oder None."""
    req = urllib.request.Request("https://api.github.com/repos/%s/releases/latest" % REPO,
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "Kamera-Linux-Updater"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.loads(r.read().decode("utf-8"))
    tag = rel.get("tag_name", "")
    if not is_newer(tag, VERSION):
        return None
    kind = package_type() or ("deb" if shutil.which("dpkg") else "rpm")
    asset = None
    for a in rel.get("assets", []):
        if a.get("name", "").endswith("." + kind):
            asset = a
            break
    return {"version": re.sub(r"-build\d+$", "", tag.lstrip("vV")), "url": asset and asset["browser_download_url"],
            "size": asset and asset.get("size", 0), "name": asset and asset["name"], "notes": rel.get("body", ""),
            "page": rel.get("html_url", "")}


def download(info, progress=None):
    os.makedirs(os.path.join(CACHE_DIR, "updates"), exist_ok=True)
    path = os.path.join(CACHE_DIR, "updates", info["name"])
    req = urllib.request.Request(info["url"], headers={"User-Agent": "Kamera-Linux-Updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(path + ".part", "wb") as f:
        total = int(r.headers.get("Content-Length") or info.get("size") or 0)
        done = 0
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(path + ".part", path)
    return path


def install_command(path):
    """Installationsbefehl über den Paketmanager – Abhängigkeiten zieht er aus den Distributions-Quellen."""
    if path.endswith(".deb"):
        if shutil.which("apt-get"):
            return ["pkexec", "apt-get", "install", "-y", path]
        return ["pkexec", "dpkg", "-i", path]
    if shutil.which("dnf"):
        return ["pkexec", "dnf", "install", "-y", path]
    if shutil.which("zypper"):
        return ["pkexec", "zypper", "--non-interactive", "install", "--allow-unsigned-rpm", path]
    return ["pkexec", "rpm", "-U", path]


def install(path):
    """Fragt über polkit nach dem Passwort und installiert. Liefert (ok, Ausgabe)."""
    if not shutil.which("pkexec"):
        return False, "pkexec (polkit) fehlt – bitte manuell installieren:\n" + " ".join(install_command(path)[1:])
    p = subprocess.run(install_command(path), capture_output=True, text=True)
    return p.returncode == 0, (p.stdout + p.stderr)[-2000:]
