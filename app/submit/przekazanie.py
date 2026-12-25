"""Formularze, które kończysz w swojej przeglądarce.

Aplikacja trzyma dane, które zatwierdziłeś przyciskiem „Wyślij”, dodatek z folderu pomocnik wpisuje je na stronie, a ostatnie kliknięcie należy do Ciebie.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..config import KATALOG, Config
from ..db import WYSLANE, Baza
from ..text import czysc, norm, poczatek_cv, skroc
from .formularz import ADRES_POTWIERDZENIA, DALEJ, POTWIERDZENIE, WYSLIJ, zapisz_budowe
from .pola import Kontekst, Pole, decyduj

log = logging.getLogger("aplikator.przekazanie")

FOLDER = KATALOG / "pomocnik"
WAZNE = 2 * 3600.0                      # s: po tym czasie zatwierdzone dane nie trafią już do żadnego formularza


@dataclass
class Zadanie:
    oid: int
    adres: str
    tytul: str
    firma: str
    pdf: Path
    kontekst: Kontekst
    od: float = field(default_factory=time.monotonic)
    nazwa: str = field(default_factory=lambda: f"{datetime.now():%Y%m%d_%H%M%S}")
    kroki: list[dict[str, Any]] = field(default_factory=list)
    pomocnik: str = ""                  # wersja dodatku, który ostatnio pytał o tę ofertę


_ZADANIA: dict[int, Zadanie] = {}


def wersja_pomocnika() -> str:
    return json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))["version"]


PROGRAM = wersja_pomocnika()            # wersja z chwili uruchomienia: nowszy pomocnik nie wypełnia formularzy według starych reguł


def pochodzenie() -> str:
    """Nagłówek Origin dodatku. Identyfikator wynika z klucza w manifeście, a strony internetowe nie potrafią go podrobić."""
    klucz = json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))["key"]
    return "chrome-extension://" + "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(base64.b64decode(klucz)).hexdigest()[:32])


def dodaj(z: Zadanie) -> None:
    _ZADANIA[z.oid] = z


def usun(oid: int) -> None:
    _ZADANIA.pop(oid, None)


def _numer(adres: str) -> str:
    """Numer oferty z Pracuj.pl w adresie."""
    m = re.findall(r"\d{8,}", urlsplit(adres).path)
    return m[-1] if m else ""


def _w(host: str, domena: str) -> bool:
    return host == domena or host.endswith("." + domena)


def znajdz(adres: str, oid: int | None = None, reczna: bool = False) -> Zadanie | None:
    """Oferta, którą ma wypełnić ta karta. Na Pracuj.pl decyduje numer oferty, dalej to, z której karty formularz się otworzył,
    a na stronach firm (reczna) Twoje kliknięcie ikony pomocnika."""
    teraz = time.monotonic()
    for stare in [k for k, z in _ZADANIA.items() if teraz - z.od > WAZNE]:
        usun(stare)
    u = urlsplit(adres)
    host = u.hostname or ""
    if _w(host, "linkedin.com"):
        return None                     # tam aplikacja niczego nie wypełnia
    if _w(host, "pracuj.pl"):
        if not u.path.startswith(("/aplikuj", "/aplikowanie")):
            return None
        numer = _numer(adres)
        return next((z for z in _ZADANIA.values() if _numer(z.adres) == numer), None) if numer else _ZADANIA.get(oid or 0)
    return _ZADANIA.get(oid or 0) or (max(_ZADANIA.values(), key=lambda z: z.od, default=None) if reczna else None)


def opis(z: Zadanie) -> dict[str, Any]:
    return {"program": PROGRAM, "oid": z.oid, "tytul": z.tytul, "firma": z.firma, "plik": z.pdf.name, "plik_od": len(poczatek_cv(z.kontekst.master.kto)) + 4, "sciezka": str(z.pdf), "potwierdzenie": POTWIERDZENIE.pattern, "adres_potwierdzenia": ADRES_POTWIERDZENIA.pattern}


def plan(cfg: Config, z: Zadanie, adres: str, pola: list[dict[str, Any]], przyciski: list[dict[str, Any]], konto: str = "", cv: str = "") -> dict[str, Any]:
    """Co wpisać w pola na tej stronie. Te same reguły, co przy wysyłaniu przez aplikację."""
    host = urlsplit(adres).hostname or ""
    portal = _w(host, "pracuj.pl") or _w(host, "erecruiter.pl")
    k = replace(z.kontekst, pracuj=z.kontekst.pracuj and portal)
    lista = [Pole(**{n: p[n] for n in Pole.__dataclass_fields__ if n in p}) for p in pola]
    wynik, pytania, decyzje = [], [], []
    for p in lista:
        p.opis = czysc(p.opis)
        d = decyduj(p, k)
        if p.maks and len(d.wartosc) > p.maks:
            d.rodzaj = "pytanie"        # tekst się nie mieści, a ucięty mógłby zmienić sens
        decyzje.append((p, d))
        wynik.append({"nr": p.nr, "rodzaj": d.rodzaj, "wartosc": d.wartosc if d.rodzaj == "wartosc" else "", "i": p.opcje.index(d.wartosc) if d.rodzaj == "wartosc" and d.wartosc in p.opcje else None})
        if d.rodzaj == "pytanie":
            pytania.append({"nr": p.nr, "opis": skroc(p.opis or p.podpowiedz or "pole bez opisu", 90), "wymagane": p.wymagane})
    znajdz_przycisk = lambda wzor, kolejnosc: next((b["nr"] for b in kolejnosc if wzor.match(norm(b["tekst"]))), None)
    krok = zapisz_budowe(cfg, z.nazwa, z.kroki, adres, decyzje, przyciski)
    if krok:
        log.info("Pomocnik: strona %s formularza oferty %s, pytań: %s%s", len(z.kroki), z.oid, len(pytania), f", CV: {cv}" if cv else "")
    inne = z.kontekst.pracuj and konto and z.kontekst.konto and konto.lower() != z.kontekst.konto.lower()
    return {"pola": wynik, "pytania": pytania, "dalej": znajdz_przycisk(DALEJ, przyciski), "wyslij": znajdz_przycisk(WYSLIJ, list(reversed(przyciski))),
            "firma": any(norm(b["tekst"]) == "kontynuuj aplikowanie" for b in przyciski),
            "uwaga": f"Zalogowane jest konto {konto}, a Aplikator czyta pocztę {z.kontekst.konto}, więc nie zobaczy odpowiedzi na tę aplikację." if inne else ""}


def plik(z: Zadanie) -> dict[str, str]:
    return {"nazwa": z.pdf.name, "dane": base64.b64encode(z.pdf.read_bytes()).decode()}


def zakoncz(baza: Baza, z: Zadanie, dowod: str) -> None:
    """Strona pokazała potwierdzenie po Twoim kliknięciu."""
    usun(z.oid)
    o = baza.oferta(z.oid)
    if o and o["status"] not in WYSLANE:
        baza.status(z.oid, "wyslana", f"Strona potwierdziła przyjęcie: „{skroc(czysc(dowod), 80)}”", powod="")
