"""Start razem z Windowsem: mały plik w folderze Autostart. Włączasz i wyłączasz go w aplikacji."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _plik() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if sys.platform != "win32" or not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Aplikator.cmd"


def _tresc(katalog: Path) -> str:
    bat = str(katalog / "start.bat").replace("%", "%%")
    # Zminimalizowane okno, bez otwierania przeglądarki. Polskie litery w ścieżce wymagają kodowania UTF-8
    return ("" if bat.isascii() else "@chcp 65001 >nul\r\n") + f'@start "Aplikator" /min "{bat}" --bez-okna\r\n'


def stan(katalog: Path) -> dict[str, bool]:
    p = _plik()
    return {"dostepny": p is not None, "wlaczony": bool(p and p.exists() and p.read_bytes() == _tresc(katalog).encode("utf-8"))}


def ustaw(katalog: Path, wlacz: bool) -> dict[str, bool]:
    p = _plik()
    if p is None:
        raise ValueError("Start z systemem działa tylko na Windowsie")
    if wlacz:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_tresc(katalog).encode("utf-8"))
    else:
        p.unlink(missing_ok=True)
    return stan(katalog)
