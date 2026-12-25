"""Wspólny interfejs źródeł."""
from __future__ import annotations

import json
import re
from typing import Any, Iterator

from bs4 import BeautifulSoup

from ..config import Config
from ..oferta import Oferta
from ..pobieranie import Pobieracz
from ..sekcje import adres_do_aplikacji, fakty, z_blokow
from ..text import bloki, czysc, jezyk, tekst_z_html

zarejestrowane: dict[str, type["Zrodlo"]] = {}


class Zrodlo:
    """Źródło podaje listę ofert i potrafi dociągnąć szczegóły jednej z nich."""
    klucz = ""
    nazwa = ""

    def __init_subclass__(cls, **kw: Any) -> None:
        super().__init_subclass__(**kw)
        if cls.klucz:
            zarejestrowane[cls.klucz] = cls

    def __init__(self, cfg: Config, pob: Pobieracz):
        self.cfg, self.pob = cfg, pob
        self.ust = cfg.get(f"zrodla.{self.klucz}", {}) or {}
        self.uwagi: list[str] = []

    def lista(self) -> Iterator[Oferta]:
        raise NotImplementedError

    def szczegoly(self, o: Oferta) -> Oferta:
        """Domyślnie: otwórz stronę ogłoszenia i odczytaj ją ogólnym parserem."""
        return uzupelnij_z_html(o, self.pob.tekst(o.url))


def uzupelnij_z_blokow(o: Oferta, bl: list[tuple[str, str]]) -> Oferta:
    """Uzupełnia treść, sekcje i fakty na podstawie bloków tekstu."""
    if not o.tresc:
        o.tresc = "\n".join(("• " if r == "punkt" else "") + t for r, t in bl)
    s = z_blokow(bl)
    for k, v in s.items():
        if v and not o.sekcje.get(k):
            o.sekcje[k] = v
    return domknij(o)


def domknij(o: Oferta) -> Oferta:
    """Ostatni krok wspólny dla wszystkich źródeł: fakty, język, adres e-mail do aplikacji."""
    for k, v in fakty(o.tresc).items():
        o.fakty.setdefault(k, v)
    if not o.stawka and o.fakty.get("stawka"):
        # na liście sama kwota, całe zdanie zostaje w szczegółach
        m = re.search(r"(?:od |do )?\d[\d\s.,]*(?:\s?(?:-|–|do|to)\s?\d[\d\s.,]*)?\s*(?:zł|PLN)(?:\s*(?:brutto|netto|gross|net)\b)?(?:\s*(?:/|na|za|per)\s*\w+)?", o.fakty["stawka"], re.I)
        o.stawka = czysc(m.group(0)) if m else o.fakty["stawka"]
    if not o.jezyk and o.tresc:
        o.jezyk = jezyk(o.tresc)
    if not o.umowa and o.tresc:
        from ..filtry import _umowa_w_tekscie
        u = _umowa_w_tekscie(o.tresc)
        if u:
            o.umowa = ["umowa zlecenie" if u == "zlecenie" else "umowa o staż / praktyki"]
    if not o.aplikuj:
        o.aplikuj = {"rodzaj": "strona", "adres": o.url}
    mail = adres_do_aplikacji(o.tresc)
    if mail and o.aplikuj.get("rodzaj") == "strona":
        o.aplikuj = {"rodzaj": "email", "adres": mail, "strona": o.url}
    o.ma_szczegoly = True
    return o


def jsonld(html: str) -> dict[str, Any] | None:
    """Pierwszy obiekt JobPosting ze strony."""
    for s in BeautifulSoup(html, "lxml").find_all("script", type="application/ld+json"):
        try:
            d = json.loads(s.string or s.get_text() or "", strict=False)
        except json.JSONDecodeError:
            continue
        kolejka = [d]
        while kolejka:
            x = kolejka.pop(0)
            if isinstance(x, list):
                kolejka += x
            elif isinstance(x, dict):
                typ = x.get("@type")
                if typ == "JobPosting" or (isinstance(typ, list) and "JobPosting" in typ):
                    return x
                kolejka += [v for v in x.values() if isinstance(v, (dict, list))]
    return None


_TYP_UMOWY = {"INTERN": "staż", "TEMPORARY": "", "CONTRACTOR": "", "FULL_TIME": "", "PART_TIME": ""}


def z_jsonld(o: Oferta, d: dict[str, Any]) -> Oferta:
    o.tytul = o.tytul or czysc(d.get("title"))
    org = d.get("hiringOrganization") or {}
    if not o.firma:
        o.firma = czysc(org.get("name") if isinstance(org, dict) else str(org))
    if not o.lokalizacja:
        miejsca = d.get("jobLocation") or []
        miejsca = miejsca if isinstance(miejsca, list) else [miejsca]
        nazwy = []
        for m in miejsca:
            a = (m or {}).get("address") if isinstance(m, dict) else None
            if isinstance(a, dict):
                nazwy.append(czysc(a.get("addressLocality") or a.get("addressRegion")))
            elif isinstance(a, str):
                nazwy.append(czysc(a))
        o.lokalizacja = ", ".join(dict.fromkeys(x for x in nazwy if x))
    if str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        o.zdalna = True
    typ = d.get("employmentType") or []
    for x in (typ if isinstance(typ, list) else [typ]):
        n = _TYP_UMOWY.get(str(x).upper(), "")
        if n and n not in o.poziom:
            o.poziom.append(n)
    o.opublikowano = o.opublikowano or str(d.get("datePosted") or "")[:25]
    o.wygasa = o.wygasa or str(d.get("validThrough") or "")[:25]
    pensja = d.get("baseSalary")
    if isinstance(pensja, dict) and not o.stawka:
        w = pensja.get("value") or {}
        if isinstance(w, dict) and (w.get("minValue") or w.get("value")):
            od, do = w.get("minValue") or w.get("value"), w.get("maxValue")
            jedn = {"HOUR": "godz.", "MONTH": "mies.", "YEAR": "rok"}.get(str(w.get("unitText", "")).upper(), "")
            o.stawka = f"{od}" + (f"–{do}" if do and do != od else "") + f" {pensja.get('currency', 'PLN')}" + (f" / {jedn}" if jedn else "")
    opis = d.get("description") or ""
    if "&lt;" in opis:
        import html as h
        opis = h.unescape(opis)
    return uzupelnij_z_blokow(o, bloki(opis))


def uzupelnij_z_html(o: Oferta, html: str) -> Oferta:
    """Ogólny parser strony ogłoszenia: najpierw dane strukturalne, potem nagłówki."""
    d = jsonld(html)
    if d and len(d.get("description") or "") > 200:
        return z_jsonld(o, d)
    soup = BeautifulSoup(html, "lxml")
    if not o.tytul:
        h1 = soup.find("h1")
        o.tytul = czysc(h1.get_text(" ") if h1 else (soup.title.get_text() if soup.title else ""))
    for t in soup(["nav", "header", "footer", "script", "style", "form"]):
        t.decompose()
    korpus = soup.find("main") or soup.find("article") or soup.body or soup
    return uzupelnij_z_blokow(o, bloki(str(korpus)))


def linki(html: str, wzorzec: str, baza: str) -> list[tuple[str, str]]:
    """Unikalne (adres, tekst) linków pasujących do wzorca."""
    from urllib.parse import urljoin
    wyn: dict[str, str] = {}
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        u = urljoin(baza, a["href"])
        if re.search(wzorzec, u, re.I):
            t = czysc(a.get_text(" ") or a.get("aria-label") or a.get("title"))
            if u not in wyn or len(t) > len(wyn[u]):
                wyn[u] = t
    return list(wyn.items())
