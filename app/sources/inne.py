"""Mniejsze źródła: Talent Days (dawny Absolvent), Jooble, dowolne adresy z config.yaml i linki z alertów e-mail."""
from __future__ import annotations

import re
from typing import Iterator

from bs4 import BeautifulSoup

from ..oferta import Oferta
from ..pobieranie import BladPobierania
from ..text import bloki, czysc
from .baza import Zrodlo, jsonld, linki, uzupelnij_z_blokow, uzupelnij_z_html

_LINK_OFERTY = (r"pracuj\.pl/praca/[^?#]*oferta,\d+|linkedin\.com/(comm/)?jobs/view/|/job-offer/|/oferta-pracy/|/praca-i-staz/|erecruiter\.pl/Offer|"
                r"myworkdayjobs\.com/.*/job/|smartrecruiters\.com/[^/]+/\d+|/job/[^/]+/\d+|/jobs?/[\w%-]{12,}|/oferty?/[\w%-]{10,}|/kariera/[\w%-]{12,}")


class TalentDays(Zrodlo):
    klucz, nazwa = "talentdays", "Talent Days (Absolvent)"

    def lista(self) -> Iterator[Oferta]:
        widziane: set[str] = set()
        for strona in self.ust.get("strony") or []:
            wzor = r"talentdays\.pl/praca-i-staz/[\w-]+"
            znalezione = linki(self.pob.tekst(strona), wzor, strona) or linki(self.pob.tekst(strona, przegladarka="tak"), wzor, strona)
            if not znalezione:
                self.uwagi.append("Talent Days: na liście nie widać ofert, możliwe, że strona się zmieniła")
            for u, t in znalezione:
                if u not in widziane:
                    widziane.add(u)
                    yield Oferta(url=u, tytul=t or u.rsplit("/", 1)[-1].replace("-", " "), zrodlo=self.klucz, portal_id=u.rsplit("/", 1)[-1])

    def szczegoly(self, o: Oferta) -> Oferta:
        html = self.pob.tekst(o.url)
        s = BeautifulSoup(html, "lxml")
        h1 = s.find("h1")
        if h1:
            o.tytul = czysc(h1.get_text(" "))
            nad = h1.find_previous("h2")
            if nad and not o.firma:
                o.firma = czysc(nad.get_text(" "))
        # Opis kończy się przed "Podobne oferty pracy"
        for h in s.find_all(re.compile("^h[2-4]$")):
            if re.search(r"podobne oferty|dla kandydata", h.get_text(" ").lower()):
                for e in list(h.find_all_next()):
                    e.decompose()
                h.decompose()
                break
        for t in s(["nav", "header", "footer", "script", "style"]):
            t.decompose()
        bl = bloki(str(s.find("main") or s.body or s))
        tekst = " ".join(t for _, t in bl[:40])
        if not o.lokalizacja:
            m = re.search(r"\b(Warszawa|Kraków|Wrocław|Poznań|Gdańsk|Gdynia|Katowice|Łódź|Lublin|Szczecin|Rzeszów|cała Polska)\b", tekst, re.I)
            o.lokalizacja = m.group(1) if m else ""
        o.zdalna = o.zdalna or bool(re.search(r"praca zdalna|\bzdalnie\b|100% remote", tekst, re.I) and not re.search("hybryd", tekst, re.I))
        return uzupelnij_z_blokow(o, bl)


class Jooble(Zrodlo):
    klucz, nazwa = "jooble", "Jooble"

    def lista(self) -> Iterator[Oferta]:
        klucz = self.cfg.env("JOOBLE_KLUCZ")
        if not klucz:
            self.uwagi.append("Jooble: brak JOOBLE_KLUCZ w .env, źródło pominięte")
            return
        for q in self.ust.get("zapytania") or []:
            try:
                d = self.pob.json(f"https://pl.jooble.org/api/{klucz}", metoda="POST", przegladarka="nie",
                                  json_body={"keywords": q, "location": self.ust.get("miejsce", "Warszawa"), "page": "1"})
            except BladPobierania as e:
                if "403" in str(e):
                    raise BladPobierania("klucz odrzucony. Potrzebny jest klucz z polskiej strony https://pl.jooble.org/api/about") from e
                raise
            for x in d.get("jobs") or []:
                yield Oferta(url=x.get("link", ""), portal_id=str(x.get("id", "")), zrodlo=self.klucz, tytul=czysc(BeautifulSoup(x.get("title", ""), "lxml").get_text()),
                             firma=czysc(x.get("company")), lokalizacja=czysc(x.get("location")), stawka=czysc(x.get("salary")),
                             opublikowano=str(x.get("updated", ""))[:19], skrot=czysc(BeautifulSoup(x.get("snippet", ""), "lxml").get_text(" ")))


class Adresy(Zrodlo):
    """Strony wpisane w config.yaml: pojedyncze ogłoszenia albo listy z linkami do ogłoszeń."""
    klucz, nazwa = "adresy", "Własne adresy"

    def lista(self) -> Iterator[Oferta]:
        for u in self.ust.get("lista") or []:
            try:
                html = self.pob.tekst(u)
            except BladPobierania as e:
                self.uwagi.append(str(e))
                continue
            if jsonld(html) or re.search(_LINK_OFERTY, u):
                o = Oferta(url=u, tytul="", zrodlo=self.klucz)
                yield uzupelnij_z_html(o, html)
                continue
            for adres, t in linki(html, _LINK_OFERTY, u):
                if len(t) > 5:
                    yield Oferta(url=adres, tytul=t, zrodlo=self.klucz)


class AlertyMail(Zrodlo):
    """Linki do ofert z alertów w skrzynce. Zbiera je monitor poczty."""
    klucz, nazwa = "alerty_mail", "Alerty e-mail"
    do_wczytania: list[tuple[str, str, str]] = []   # (adres, tytuł, firma), ustawia pipeline

    def lista(self) -> Iterator[Oferta]:
        for u, tytul, firma in self.do_wczytania:
            yield Oferta(url=u, tytul=tytul, firma=firma, zrodlo=self.klucz)

    def szczegoly(self, o: Oferta) -> Oferta:
        html = self.pob.tekst(o.url)
        if "pracuj.pl" in o.url:
            from .pracuj import dane_strony, ze_szczegolow
            return ze_szczegolow(o, dane_strony(html, "jobOffer"))
        if not o.lokalizacja:
            m = re.search(r"\(([^()]*(?:Warszawa|Warsaw|PL)[^()]*)\)", o.tytul)
            if m:
                o.lokalizacja = czysc(m.group(1))
                o.tytul = czysc(o.tytul.replace(m.group(0), ""))
        return uzupelnij_z_html(o, html)
