"""Pfade und Grundeinstellungen."""
import os
import sys
from pathlib import Path

APP_NAME = "TJ-Rechnungen"
APP_VERSION = "1.0.0"


def app_dir() -> Path:
    """Ordner mit den Programmdateien (auch in der gepackten .exe)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def default_data_dir() -> Path:
    env = os.environ.get("TJ_RECHNUNGEN_DATA")
    if env:
        return Path(env)
    return Path.home() / "Documents" / APP_NAME


# Ein kleiner Zeiger-Datei im Benutzerprofil merkt sich, wo die Daten liegen
POINTER_FILE = Path.home() / f".{APP_NAME.lower()}_datapath"


def data_dir() -> Path:
    if os.environ.get("TJ_RECHNUNGEN_DATA"):
        d = Path(os.environ["TJ_RECHNUNGEN_DATA"])
    elif POINTER_FILE.exists():
        d = Path(POINTER_FILE.read_text(encoding="utf-8").strip())
    else:
        d = default_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def set_data_dir(path: Path) -> None:
    POINTER_FILE.write_text(str(path), encoding="utf-8")


def font_path(bold: bool = False) -> str:
    name = "LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"
    return str(app_dir() / "fonts" / name)


# Ordnerstruktur im Datenordner
def p_archive_out() -> Path:      # festgeschriebene Ausgangsrechnungen (unveränderbar)
    return data_dir() / "Archiv" / "Ausgangsrechnungen"


def p_archive_offers() -> Path:
    return data_dir() / "Archiv" / "Angebote"


def p_archive_dunning() -> Path:
    return data_dir() / "Archiv" / "Mahnungen"


def p_receipts() -> Path:         # Eingangsbelege nach Jahr/Kategorie
    return data_dir() / "Belege"


def p_export() -> Path:
    return data_dir() / "Export"


def p_backup() -> Path:
    return data_dir() / "Sicherungen"


def db_path() -> Path:
    return data_dir() / "rechnungen.db"
