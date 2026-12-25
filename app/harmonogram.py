"""Zadania cykliczne: sprawdzanie poczty i szukanie ofert. Nic tu nie wysyła aplikacji.

Co minutę sprawdza, czy od ostatniego przebiegu minęła zaplanowana godzina. Dzięki temu nadrabia szukanie
po włączeniu aplikacji i po uśpieniu komputera, a bez internetu czeka, aż połączenie wróci.
"""
from __future__ import annotations

import logging
import socket
import threading
from datetime import datetime, time, timedelta
from typing import Any, Callable

from .config import Config
from .db import Baza

log = logging.getLogger("aplikator.harmonogram")


def jest_internet() -> bool:
    for host in ("www.pracuj.pl", "www.google.com"):
        try:
            socket.create_connection((host, 443), timeout=4).close()
            return True
        except OSError:
            continue
    return False


def godziny(cfg: Config, rodzaj: str) -> list[time]:
    wyn = []
    for g in cfg.get(f"{rodzaj}.godziny") or []:
        try:
            h, m = (int(x) for x in str(g).split(":"))
            wyn.append(time(h, m))
        except ValueError:
            log.warning("Nieprawidłowa godzina w config.yaml: %s", g)
    return sorted(set(wyn))


class Harmonogram:
    """zadania: {"poczta": (czy gotowe, funkcja), "szukanie": (...)} w kolejności wykonywania."""

    def __init__(self, cfg: Config, baza: Baza, zadania: dict[str, tuple[Callable[[], bool], Callable[[], Any]]], internet: Callable[[], bool] = jest_internet):
        self.baza, self.zadania, self.internet = baza, zadania, internet
        self.godziny = {r: godziny(cfg, r) for r in zadania}
        self._koniec = threading.Event()
        self._watek = threading.Thread(target=self._petla, name="harmonogram", daemon=True)

    def start(self) -> None:
        self._watek.start()

    def stop(self) -> None:
        self._koniec.set()

    def zalegle(self, rodzaj: str, teraz: datetime) -> bool:
        """Czy od początku ostatniego dokończonego przebiegu minęła zaplanowana godzina (dzisiaj albo wczoraj)."""
        pory = [datetime.combine(teraz.date() - timedelta(days=d), g) for d in (0, 1) for g in self.godziny[rodzaj]]
        ostatnia = max((p for p in pory if p <= teraz), default=None)
        if ostatnia is None:
            return False
        r = self.baza.jeden("SELECT MAX(start) s FROM przebiegi WHERE rodzaj=? AND koniec IS NOT NULL", rodzaj)
        return not (r and r["s"]) or r["s"] < ostatnia.isoformat(timespec="seconds")

    def tyk(self, teraz: datetime | None = None) -> list[str]:
        """Uruchamia zaległe zadania. Zwraca nazwy wykonanych."""
        teraz = teraz or datetime.now()
        do_zrobienia = [r for r, (gotowe, _) in self.zadania.items() if self.zalegle(r, teraz) and gotowe()]
        if not do_zrobienia or not self.internet():
            return []
        for r in do_zrobienia:
            try:
                self.zadania[r][1]()
            except Exception:
                log.exception("Zadanie: %s", r)
        return do_zrobienia

    def _petla(self) -> None:
        while True:
            try:
                self.tyk()
            except Exception:
                log.exception("Harmonogram")
            if self._koniec.wait(60):
                return

    def nastepne(self, teraz: datetime | None = None) -> dict[str, str]:
        teraz = teraz or datetime.now()
        wyn = {}
        for r, g in self.godziny.items():
            pory = [datetime.combine(teraz.date() + timedelta(days=d), x) for d in (0, 1) for x in g]
            pora = min((p for p in pory if p > teraz), default=None)
            if pora:
                wyn[r] = pora.isoformat(timespec="seconds")
        return wyn
