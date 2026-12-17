"""Updates aus den GitHub-Releases: prüfen, Installer laden (mit SHA-256-Prüfung) und still ausführen."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

from . import config

REPO = "TJ-Manufaktur/Invoice_Program"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
SETUP_ASSET = "TJ-Rechnungen-Setup.exe"


def _v(s: str):
    s = (s or "").strip().lstrip("vV")
    out = []
    for part in s.split("."):
        num = "".join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def is_installed() -> bool:
    """Nur die installierte .exe kann sich selbst aktualisieren (nicht der Quellcode-Start)."""
    return bool(getattr(sys, "frozen", False)) and sys.platform.startswith("win")


def _get(url, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"{config.APP_NAME}/{config.APP_VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check() -> dict:
    """Gibt {'available', 'current', 'latest', 'notes', 'setup_url', 'sha_url'} zurück."""
    data = json.loads(_get(API_LATEST))
    latest = data.get("tag_name", "")
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    return {
        "available": _v(latest) > _v(config.APP_VERSION) and SETUP_ASSET in assets,
        "current": config.APP_VERSION,
        "latest": latest.lstrip("vV"),
        "notes": data.get("body") or "",
        "setup_url": assets.get(SETUP_ASSET),
        "sha_url": assets.get(SETUP_ASSET + ".sha256"),
        "page": data.get("html_url"),
    }


def download_setup(info: dict, progress=None) -> str:
    target = os.path.join(tempfile.gettempdir(), f"TJ-Rechnungen-Setup-{info['latest']}.exe")
    req = urllib.request.Request(info["setup_url"], headers={"User-Agent": config.APP_NAME})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as r, open(target, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress and total:
                progress(f"Update wird geladen … {done * 100 // total} %")
    if info.get("sha_url"):
        expected = _get(info["sha_url"]).decode().split()[0].strip().lower()
        if expected != h.hexdigest():
            os.unlink(target)
            raise RuntimeError("Prüfsumme des Updates stimmt nicht – Update abgebrochen.")
    return target


def run_setup(path: str):
    """Startet den Installer still. Er lädt die neue Version, ersetzt die Programmdateien
    und startet TJ-Rechnungen danach neu. Die Daten in Dokumente\\TJ-Rechnungen bleiben unberührt."""
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                     creationflags=flags if sys.platform.startswith("win") else 0, close_fds=True)
