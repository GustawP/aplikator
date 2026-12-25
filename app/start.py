"""Lista startowa: własne oferty z start/oferty.json, a w trybie próbnym bez tego pliku wymyślone ogłoszenia."""
from __future__ import annotations

import json
import re
from dataclasses import fields
from datetime import date, timedelta
from typing import Any

from .config import Config
from .db import Baza
from .filtry import ocen
from .oferta import Oferta

_POLA = {f.name for f in fields(Oferta)}


def _data(x: Any, dzis: date) -> Any:
    """'+3' w przykładach oznacza za trzy dni, żeby ich nabór nigdy nie był zakończony."""
    return (dzis + timedelta(days=int(x))).isoformat() if isinstance(x, str) and re.fullmatch(r"[+-]\d+", x) else x


def wczytaj(cfg: Config, baza: Baza, dzis: date | None = None) -> int:
    plik = cfg.katalog / "start" / "oferty.json"
    if cfg.dry_run and not plik.exists():
        plik = plik.with_name("oferty.example.json")
    if baza.wez("start_wczytany") or not plik.exists():
        return 0
    nowe = 0
    for d in json.loads(plik.read_text(encoding="utf-8"))["oferty"]:
        o = Oferta(**{k: _data(v, dzis or date.today()) if k in ("opublikowano", "wygasa") else v for k, v in d.items() if k in _POLA})
        if baza.znajdz_url(o.url):
            continue
        ta_sama = baza.znajdz_odcisk(o.odcisk) or baza.znajdz_to_samo(o)
        if ta_sama:
            baza.dodaj_link(ta_sama["id"], o.url, o.zrodlo)
            continue
        w = ocen(o, cfg, dzis)
        o.kategoria = w.kategoria
        baza.dodaj(o, "czeka_na_decyzje" if w.przeszla else "odfiltrowana", powod=w.powod, wynik=w, opis="Lista startowa")
        nowe += w.przeszla
    baza.ustaw("start_wczytany", "tak")
    return nowe
