"""Uruchamianie: python -m app [--dry-run] [--szukaj] [--poczta] [--bez-okna]"""
from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler

from . import __version__
from .config import Config
from .db import Baza


def main() -> int:
    a = argparse.ArgumentParser(prog="aplikator", description="Zbiera oferty staży, przygotowuje CV i wysyła je dopiero po Twoim kliknięciu.")
    a.add_argument("--dry-run", action="store_true", help="tryb próbny: przycisk Wyślij tylko symuluje wysyłkę, dane w osobnej bazie")
    a.add_argument("--szukaj", action="store_true", help="jedno szukanie ofert w konsoli, bez interfejsu")
    a.add_argument("--zrodla", default="", help="z --szukaj: tylko podane źródła, np. pracuj,firmy")
    a.add_argument("--poczta", action="store_true", help="jedno sprawdzenie poczty w konsoli, bez interfejsu")
    a.add_argument("--bez-okna", action="store_true", help="nie otwieraj przeglądarki przy starcie")
    arg = a.parse_args()

    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    for n in ("httpx", "uvicorn.access"):
        logging.getLogger(n).setLevel(logging.WARNING)

    cfg = Config(dry_run=arg.dry_run)
    baza = Baza(cfg.baza)
    if arg.szukaj or arg.poczta:
        if arg.szukaj:
            from .pipeline import szukaj
            print(json.dumps(szukaj(cfg, baza, [z for z in arg.zrodla.split(",") if z] or None), ensure_ascii=False, indent=2))
        if arg.poczta:
            from .mail.monitor import sprawdz
            print(json.dumps(sprawdz(cfg, baza), ensure_ascii=False, indent=2))
        from .pdf import DRUKARKA
        DRUKARKA.zamknij()
        return 0

    port = cfg.port
    adres = f"http://127.0.0.1:{port}"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            print(f"Aplikacja już działa: {adres}")
            webbrowser.open(adres)
            return 0

    # To samo, co w oknie konsoli, zostaje w pliku: po błędzie widać, co się stało
    dziennik = RotatingFileHandler(cfg.dane_dir / "dziennik.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    dziennik.setFormatter(logging.Formatter("%(asctime)s  %(name)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
    logging.getLogger().addHandler(dziennik)

    from . import porzadki
    from .paczka import przygotuj_brakujace
    from .start import wczytaj
    from .web.serwer import utworz
    import uvicorn
    wczytaj(cfg, baza)
    porzadki.przy_starcie(cfg, baza)
    threading.Thread(target=przygotuj_brakujace, args=(cfg, baza), daemon=True).start()
    print(f"\n  Aplikator {__version__}{'  (TRYB PRÓBNY: nic nie zostanie wysłane)' if cfg.dry_run else ''}\n  Otwórz: {adres}\n  Zamknij to okno, żeby wyłączyć aplikację.\n")
    if cfg.get("aplikacja.otworz_przegladarke", True) and not arg.bez_okna:
        threading.Timer(1.2, webbrowser.open, [adres]).start()
    uvicorn.run(utworz(cfg, baza), host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
