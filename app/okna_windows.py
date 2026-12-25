"""Windows: czy Chrome z profilem aplikacji ma jeszcze okno i jak go zakończyć, gdy został w tle.

Chrome potrafi działać dalej po zamknięciu ostatniego okna, np. gdy jakiś dodatek ma zgodę na pracę w tle. Blokuje wtedy profil
aplikacji, a na ekranie nie ma czego zamknąć. Moduł dotyka tylko procesu z profilem aplikacji, Twojej zwykłej przeglądarki nigdy.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("aplikator.okna")

_BEZ_KONSOLI = 0x08000000                       # CREATE_NO_WINDOW
_WIADOMOSCI = -3                                # HWND_MESSAGE: okna, których nie widać i które służą tylko do porozumiewania się procesów
_lista: dict[str, tuple[float, int | None]] = {}


def proces(profil: Path) -> int | None:
    """Numer głównego procesu Chrome (albo Edge), który używa tego profilu. None, gdy go nie ma albo nie da się ustalić."""
    if sys.platform != "win32":
        return None
    try:
        return _z_okna_wiadomosci(profil) or _z_listy_procesow(profil)
    except Exception as e:
        log.warning("Szukanie procesu przeglądarki: %s", e)
        return None


def _user32() -> Any:
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.FindWindowExW.argtypes, u.FindWindowExW.restype = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR], w.HWND
    u.GetWindowThreadProcessId.argtypes, u.GetWindowThreadProcessId.restype = [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD
    u.IsWindowVisible.argtypes, u.IsWindowVisible.restype = [w.HWND], w.BOOL
    u.GetWindowRect.argtypes, u.GetWindowRect.restype = [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL
    return u


def _czyje(u: Any, okno: Any) -> int:
    import ctypes
    from ctypes import wintypes as w
    pid = w.DWORD()
    u.GetWindowThreadProcessId(okno, ctypes.byref(pid))
    return pid.value


def _z_okna_wiadomosci(profil: Path) -> int | None:
    """Tak samo Chrome szuka swojej działającej kopii: jej ukryte okno ma w tytule ścieżkę profilu."""
    from ctypes import wintypes as w
    u = _user32()
    okno = u.FindWindowExW(w.HWND(_WIADOMOSCI), None, "Chrome_MessageWindow", str(profil))
    return (_czyje(u, okno) or None) if okno else None


def _z_listy_procesow(profil: Path) -> int | None:
    """Zapasowo: proces, który ma ten profil w swoim poleceniu. Pytanie trwa około sekundy, więc najwyżej raz na 20 s."""
    kiedy, pid = _lista.get(str(profil), (-100.0, None))
    if time.monotonic() - kiedy < 20:
        return pid
    skrypt = ("Get-CimInstance Win32_Process -Filter 'Name=''chrome.exe'' OR Name=''msedge.exe''' | "
              "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($env:APLIKATOR_PROFIL.ToLower()) -and -not $_.CommandLine.Contains('--type=') } | "
              "Select-Object -First 1 -ExpandProperty ProcessId")
    w = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", skrypt], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "APLIKATOR_PROFIL": str(profil)}, creationflags=_BEZ_KONSOLI)
    pid = int(w.stdout) if w.stdout.strip().isdigit() else None
    _lista[str(profil)] = (time.monotonic(), pid)
    return pid


def ma_okno(pid: int) -> bool:
    """Czy proces ma okno, które da się zamknąć (także zminimalizowane). Gdy nie wiadomo, to tak: wtedy niczego nie kończymy."""
    try:
        return _ma_okno(pid)
    except Exception as e:
        log.warning("Sprawdzanie okien przeglądarki: %s", e)
        return True


def _ma_okno(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes as w
    u, znalezione = _user32(), []
    typ = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u.EnumWindows.argtypes, u.EnumWindows.restype = [typ, w.LPARAM], w.BOOL

    def sprawdz(okno: Any, _: Any) -> bool:
        if _czyje(u, okno) == pid and u.IsWindowVisible(okno):
            r = w.RECT()
            if u.GetWindowRect(okno, ctypes.byref(r)) and r.right > r.left and r.bottom > r.top:
                znalezione.append(okno)
        return not znalezione
    u.EnumWindows(typ(sprawdz), 0)
    return bool(znalezione)


def zakoncz(pid: int) -> bool:
    """Kończy proces razem z jego procesami pomocniczymi."""
    try:
        kod = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30, creationflags=_BEZ_KONSOLI).returncode
    except (OSError, subprocess.SubprocessError) as e:
        kod = type(e).__name__
    if kod:
        log.warning("Nie udało się zakończyć przeglądarki w tle (%s)", kod)
    return not kod
