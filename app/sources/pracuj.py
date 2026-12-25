"""Pracuj.pl: lista i szczegóły z danych __NEXT_DATA__ osadzonych w stronie."""
from __future__ import annotations

import json
import re
from typing import Any, Iterator

from ..oferta import Oferta
from ..pobieranie import BladPobierania
from ..text import czysc
from .baza import Zrodlo, domknij


UMOWY = {0: "umowa o pracę", 1: "umowa o dzieło", 2: "umowa zlecenie", 3: "kontrakt B2B", 4: "umowa na zastępstwo",
         5: "umowa agencyjna", 6: "umowa o pracę tymczasową", 7: "umowa o staż / praktyki"}
POZIOMY = {1: "praktykant / stażysta", 2: "pracownik fizyczny", 3: "asystent", 17: "młodszy specjalista (junior)", 4: "specjalista (mid)",
           18: "starszy specjalista (senior)", 19: "ekspert", 5: "kierownik", 20: "menedżer", 6: "dyrektor", 21: "prezes"}
WYMIARY = {0: "pełny etat", 1: "część etatu", 2: "dodatkowa / tymczasowa"}
TRYBY = {"hybrid": "praca hybrydowa", "home-office": "praca zdalna", "full-office": "praca stacjonarna", "mobile": "praca mobilna"}


def dane_strony(html: str, klucz: str) -> dict[str, Any]:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise BladPobierania("Pracuj.pl zmienił budowę strony (brak danych ofert)")
    pytania = json.loads(m.group(1))["props"]["pageProps"]["dehydratedState"]["queries"]
    for q in pytania:
        if q.get("queryKey", [None])[0] == klucz:
            return q["state"]["data"]
    raise BladPobierania(f"Pracuj.pl nie zwrócił danych „{klucz}”")


def z_listy(g: dict[str, Any]) -> Oferta | None:
    """Jedna pozycja listy ofert."""
    warianty = g.get("offers") or []
    if not warianty:
        return None
    w = next((x for x in warianty if "warszawa" in (x.get("displayWorkplace") or "").lower()), warianty[0])
    tryby = [czysc(x) for x in g.get("workModes") or []]
    return Oferta(
        url=w["offerAbsoluteUri"], portal_id=str(w.get("partitionId") or ""), zrodlo="pracuj",
        tytul=czysc(g.get("jobTitle")), firma=czysc(g.get("companyName")), lokalizacja=czysc(w.get("displayWorkplace")),
        tryb=", ".join(tryby).lower(), zdalna=bool(g.get("isRemoteWorkAllowed")) and any("zdaln" in t.lower() for t in tryby),
        umowa=[czysc(x).lower() for x in g.get("typesOfContract") or []],
        poziom=[czysc(x).lower() for x in g.get("positionLevels") or []],
        wymiar=[czysc(x).lower() for x in g.get("workSchedules") or []],
        stawka=czysc(g.get("salaryDisplayText")), opublikowano=g.get("initialPublicated") or "",
        wygasa=g.get("expirationDate") or "", skrot=czysc(g.get("jobDescription")))


def _teksty(model: dict[str, Any] | None) -> list[str]:
    if not model:
        return []
    out = [czysc(x) for x in model.get("bullets") or []]
    out += [czysc(x) for x in model.get("paragraphs") or []]
    for p in (model.get("customItems") or []) + (model.get("items") or []):
        out.append(czysc(p.get("name") if isinstance(p, dict) else str(p)))
    # Niektórzy pracodawcy wpisują listę w jednym akapicie, z punktorami w środku
    wynik: list[str] = []
    for t in out:
        wynik += [czysc(x).strip(" ;") for x in re.split(r"\s*[•●▪]\s*|\n+", t) if czysc(x).strip(" ;")]
    return wynik


def ze_szczegolow(o: Oferta, d: dict[str, Any]) -> Oferta:
    a = d.get("attributes") or {}
    pub = d.get("publicationDetails") or {}
    zatr = a.get("employment") or {}
    o.jezyk = (d.get("jobOfferLanguage") or {}).get("isoCode", "") if isinstance(d.get("jobOfferLanguage"), dict) else str(d.get("jobOfferLanguage") or "")
    o.jezyk = o.jezyk.lower()[:2] if o.jezyk else ""
    o.tytul = czysc(a.get("jobTitle")) or o.tytul
    o.firma = czysc(a.get("displayEmployerName")) or o.firma
    o.zakonczona = bool(a.get("isArchive") or a.get("isWithdrawn")) or pub.get("isActive") is False
    o.opublikowano = pub.get("dateOfInitialPublicationUtc") or o.opublikowano
    o.wygasa = pub.get("expirationDateUtc") or o.wygasa
    miejsca = [czysc(w.get("displayAddress")) for w in a.get("workplaces") or []]
    if miejsca:
        o.lokalizacja = next((m for m in miejsca if "warszawa" in m.lower()), miejsca[0]) or o.lokalizacja
    o.zdalna = bool(zatr.get("entirelyRemoteWork")) or o.zdalna
    o.tryb = o.tryb or ", ".join(TRYBY.get(x.get("code"), czysc(x.get("name"))) for x in zatr.get("workModes") or [])
    umowy = zatr.get("typesOfContracts") or []
    # Ogłoszenia po angielsku mają angielskie nazwy, dlatego tłumaczymy je po numerach ze słownika portalu
    o.umowa = [UMOWY.get(x.get("id"), czysc(x.get("name")).lower()) for x in umowy] or o.umowa
    o.poziom = o.poziom or [POZIOMY.get(x.get("id"), czysc(x.get("name")).lower()) for x in zatr.get("positionLevels") or []]
    o.wymiar = o.wymiar or [WYMIARY.get(x.get("id"), czysc(x.get("name")).lower()) for x in zatr.get("workSchedules") or []]
    kat = a.get("leadingCategory") or {}
    o.kategoria_portalu = " / ".join(x for x in [czysc((kat.get("parent") or {}).get("name")), czysc(kat.get("name"))] if x)

    linie: list[str] = []
    for s in d.get("sections") or []:
        typ = s.get("sectionType") or ""
        if typ.startswith("about-us"):
            continue
        tytul = czysc(s.get("title"))
        glowne = _teksty(s.get("model"))
        if tytul:
            linie.append(tytul)
        linie += ["• " + x for x in glowne]
        cel = {"responsibilities": "oczekuje", "offered": "oferuje", "benefits": "oferuje", "training-space": "oferuje"}.get(typ)
        if typ == "additional-module":
            from ..sekcje import rodzaj_naglowka
            cel = rodzaj_naglowka(tytul)
            cel = cel if cel in ("oferuje", "wymaga", "oczekuje", "mile_widziane") else None
        if cel:
            # Dodatkowe moduły („Czego się u nas nauczysz?”, „Benefity”) zachowują swój tytuł jako podnagłówek
            if glowne and typ in ("additional-module", "benefits", "training-space") and o.sekcje[cel]:
                _dolacz(o.sekcje[cel], [tytul.rstrip("?:! ") + ":"])
            _dolacz(o.sekcje[cel], glowne)
        for p in s.get("subSections") or []:
            punkty = _teksty(p.get("model"))
            podtytul = czysc(p.get("title"))
            if podtytul:
                linie.append(podtytul)
            linie += ["• " + x for x in punkty]
            pt = p.get("sectionType") or ""
            if pt == "requirements-expected":
                _dolacz(o.sekcje["wymaga"], punkty)
            elif pt == "requirements-optional":
                _dolacz(o.sekcje["mile_widziane"], punkty)
            elif pt in ("technologies-expected", "technologies-optional"):
                o.technologie += [x for x in punkty if x not in o.technologie]
    o.tresc = "\n".join(linie)
    ap = a.get("applying") or {}
    er = (ap.get("eRecruiter") or {}).get("formUrl")
    adres = ap.get("applyUrl") or o.url
    if re.search(r"^https://www\.pracuj\.pl/aplikuj/", adres):
        o.aplikuj = {"rodzaj": "pracuj", "adres": adres}
    elif er:
        o.aplikuj = {"rodzaj": "erecruiter", "adres": er}
    else:
        o.aplikuj = {"rodzaj": "strona", "adres": adres}
    return domknij(o)


def _dolacz(cel: list[str], punkty: list[str]) -> None:
    for x in punkty:
        if x and x not in cel:
            cel.append(x)


class Pracuj(Zrodlo):
    klucz = "pracuj"
    nazwa = "Pracuj.pl"

    def lista(self) -> Iterator[Oferta]:
        widziane: set[str] = set()
        for adres in self.ust.get("wyszukiwania") or []:
            for strona in range(1, int(self.ust.get("maks_stron", 4)) + 1):
                u = adres + ("" if strona == 1 else ("&" if "?" in adres else "?") + f"pn={strona}")
                try:
                    d = dane_strony(self.pob.tekst(u), "jobOffers")
                except BladPobierania as e:
                    if type(e) is not BladPobierania or strona == 1:
                        raise
                    break
                grupy = d.get("groupedOffers") or []
                for g in grupy:
                    o = z_listy(g)
                    if o and o.portal_id not in widziane:
                        widziane.add(o.portal_id)
                        yield o
                if len(grupy) < 50:
                    break

    def szczegoly(self, o: Oferta) -> Oferta:
        return ze_szczegolow(o, dane_strony(self.pob.tekst(o.url), "jobOffer"))
