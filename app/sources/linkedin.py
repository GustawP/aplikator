"""LinkedIn: publiczne strony ofert, bez logowania."""
from __future__ import annotations

import re
from typing import Iterator
from urllib.parse import quote

from bs4 import BeautifulSoup

from ..oferta import Oferta
from ..pobieranie import BladPobierania
from ..text import bloki, czysc
from .baza import Zrodlo, uzupelnij_z_blokow

_API = "https://www.linkedin.com/jobs-guest/jobs/api"


def z_kart(html: str) -> list[Oferta]:
    wynik = []
    for li in BeautifulSoup(html, "lxml").find_all("li"):
        k = li.select_one("[data-entity-urn]")
        if not k:
            continue
        nr = k["data-entity-urn"].rsplit(":", 1)[-1]

        def t(sel: str) -> str:
            e = li.select_one(sel)
            return czysc(e.get_text(" ")) if e else ""
        czas = li.find("time")
        wynik.append(Oferta(url=f"https://www.linkedin.com/jobs/view/{nr}", portal_id=nr, zrodlo="linkedin",
                            tytul=t(".base-search-card__title"), firma=t(".base-search-card__subtitle"),
                            lokalizacja=t(".job-search-card__location"), opublikowano=(czas.get("datetime") if czas else "") or ""))
    return wynik


def ze_strony(o: Oferta, html: str) -> Oferta:
    s = BeautifulSoup(html, "lxml")
    for k in s.select(".description__job-criteria-item"):
        nazwa, wart = k.find("h3"), k.find("span")
        if not nazwa or not wart:
            continue
        n, w = czysc(nazwa.get_text()).lower(), czysc(wart.get_text())
        if "hierarch" in n or "seniority" in n:
            o.poziom = [] if w.lower() in ("nie dotyczy", "not applicable") else [w.lower()]
        elif "zatrudnieni" in n or "employment" in n:
            o.wymiar = [w.lower()]
    o.zakonczona = bool(s.select_one(".closed-job"))
    if s.select_one('[data-tracking-control-name*="apply-link-offsite"]'):
        o.aplikuj = {"rodzaj": "strona", "adres": o.url}
    else:
        o.aplikuj = {"rodzaj": "linkedin", "adres": o.url}
    opis = s.select_one(".show-more-less-html__markup")
    return uzupelnij_z_blokow(o, bloki(opis.decode_contents() if opis else ""))


class LinkedIn(Zrodlo):
    klucz, nazwa = "linkedin", "LinkedIn"

    def lista(self) -> Iterator[Oferta]:
        widziane: set[str] = set()
        miejsce = quote(self.ust.get("miejsce", "Warszawa"))
        for q in self.ust.get("zapytania") or []:
            for strona in range(int(self.ust.get("maks_stron", 2))):
                # f_E=1: staż; f_TPR: ostatnie 30 dni
                u = f"{_API}/seeMoreJobPostings/search?keywords={quote(q)}&location={miejsce}&f_E=1&f_TPR=r2592000&start={strona * 10}"
                try:
                    karty = z_kart(self.pob.tekst(u, przegladarka="nie"))
                except BladPobierania as e:
                    if not widziane:
                        raise
                    self.uwagi.append(f"LinkedIn przerwał listę: {e}")
                    return
                for o in karty:
                    if o.portal_id not in widziane:
                        widziane.add(o.portal_id)
                        yield o
                if len(karty) < 10:
                    break

    def szczegoly(self, o: Oferta) -> Oferta:
        return ze_strony(o, self.pob.tekst(f"{_API}/jobPosting/{re.sub(r'[^0-9]', '', o.portal_id)}", przegladarka="nie"))
