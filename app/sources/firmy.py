"""Strony karier firm: jeden konektor na system rekrutacyjny, firmy w config.yaml."""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Iterator
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..oferta import Oferta
from ..pobieranie import BladPobierania
from ..text import bloki, czysc
from .baza import Zrodlo, linki, uzupelnij_z_blokow, uzupelnij_z_html

log = logging.getLogger("aplikator.zrodla")


# --- SuccessFactors (PKO BP, JTI): oficjalny kanał RSS strony karier ---
def rss_successfactors(xml: str, firma: str) -> list[Oferta]:
    wynik = []
    for it in BeautifulSoup(xml, "xml").find_all("item"):
        tytul = czysc(it.title.get_text() if it.title else "")
        link = czysc(it.link.get_text() if it.link else "")
        if not link:
            continue
        miejsce = ""
        m = re.search(r"\(([^()]*)\)\s*$", tytul)
        if m:
            miejsce, tytul = czysc(m.group(1)), czysc(tytul[:m.start()])
        data = ""
        if it.pubDate:
            try:
                data = parsedate_to_datetime(it.pubDate.get_text().strip()).isoformat()
            except (TypeError, ValueError):
                pass
        o = Oferta(url=link.split("?")[0], tytul=tytul, firma=firma, lokalizacja=miejsce, opublikowano=data,
                   portal_id=(re.search(r"/(\d{6,})/?", link) or [None, ""])[1])
        o.aplikuj = {"rodzaj": "strona", "adres": o.url}
        wynik.append(uzupelnij_z_blokow(o, bloki(it.description.get_text() if it.description else "")))
    return wynik


def successfactors(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    baza, jez = f["adres"].rstrip("/"), f.get("jezyk", "pl_PL")
    widziane: set[str] = set()
    for s in f.get("slowa") or ["staż"]:
        xml = z.pob.tekst(f"{baza}/services/rss/job/?locale={jez}&keywords=({quote(s)})")
        for o in rss_successfactors(xml, f["nazwa"]):
            if o.url not in widziane:
                widziane.add(o.url)
                yield o


# --- Workday (ING, Erste) ---
def _workday_api(adres: str) -> tuple[str, str]:
    cz = urlsplit(adres)
    najemca = cz.netloc.split(".")[0]
    kroki = [k for k in cz.path.split("/") if k and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", k)]
    if not kroki:
        raise BladPobierania("adres Workday musi zawierać nazwę strony, np. /ICSGBLCOR")
    return f"{cz.scheme}://{cz.netloc}", f"/wday/cxs/{najemca}/{kroki[0]}"


def workday_lista(d: dict[str, Any], f: dict[str, Any]) -> list[Oferta]:
    host, _ = _workday_api(f["adres"])
    strona = [k for k in urlsplit(f["adres"]).path.split("/") if k][-1]
    wynik = []
    for p in d.get("jobPostings") or []:
        if not p.get("externalPath"):
            continue
        m = re.search(r"(\d+)", p.get("postedOn") or "")
        dni = int(m.group(1)) if m else (1 if "yesterday" in (p.get("postedOn") or "").lower() else 0)
        miejsce = czysc(p.get("locationsText"))
        if re.fullmatch(r"\d+ Locations?", miejsce):
            miejsce = ""     # kilka lokalizacji: rozstrzygną szczegóły
        wynik.append(Oferta(url=f"{host}/{strona}{p['externalPath']}", tytul=czysc(p.get("title")), firma=f["nazwa"], lokalizacja=miejsce,
                            opublikowano=(date.today() - timedelta(days=dni)).isoformat(), portal_id=(p.get("bulletFields") or [""])[0]))
    return wynik


def workday_szczegoly(o: Oferta, d: dict[str, Any]) -> Oferta:
    i = d.get("jobPostingInfo") or {}
    miejsca = [czysc(i.get("location"))] + [czysc(x) for x in i.get("additionalLocations") or []]
    o.lokalizacja = next((m for m in miejsca if re.search("warsz|warsaw", m, re.I)), miejsca[0]) or o.lokalizacja
    o.tytul = czysc(i.get("title")) or o.tytul
    o.opublikowano = i.get("startDate") or o.opublikowano
    o.zakonczona = i.get("canApply") is False or i.get("posted") is False
    if i.get("timeType"):
        o.wymiar = [{"Full time": "pełny etat", "Part time": "część etatu", "Variable time": "zmienny wymiar"}.get(i["timeType"], i["timeType"])]
    if i.get("remoteType"):
        o.tryb = czysc(i["remoteType"]).lower()
    o.aplikuj = {"rodzaj": "strona", "adres": i.get("externalUrl") or o.url}
    return uzupelnij_z_blokow(o, bloki(i.get("jobDescription") or ""))


def workday(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    host, api = _workday_api(f["adres"])
    widziane: set[str] = set()
    for s in f.get("slowa") or ["staż"]:
        for od in range(0, 60, 20):
            d = z.pob.json(f"{host}{api}/jobs", metoda="POST", json_body={"appliedFacets": {}, "limit": 20, "offset": od, "searchText": s})
            lista = workday_lista(d, f)
            for o in lista:
                if o.url not in widziane:
                    widziane.add(o.url)
                    yield o
            if len(lista) < 20:
                break


# --- SmartRecruiters (Bosch, JDE): publiczne Posting API ---
def sr_lista(d: dict[str, Any], firma: str) -> list[Oferta]:
    wynik = []
    for p in d.get("content") or []:
        m = p.get("location") or {}
        o = Oferta(url=f"https://jobs.smartrecruiters.com/{(p.get('company') or {}).get('identifier') or ''}/{p['id']}", portal_id=str(p["id"]),
                   tytul=czysc(p.get("name")), firma=firma, lokalizacja=czysc(m.get("city")), zdalna=bool(m.get("remote")),
                   tryb="praca zdalna" if m.get("remote") else "praca hybrydowa" if m.get("hybrid") else "",
                   opublikowano=p.get("releasedDate") or "")
        poz = (p.get("experienceLevel") or {}).get("id")
        if poz:
            o.poziom = [{"internship": "praktykant / stażysta", "entry_level": "junior", "associate": "specjalista",
                         "mid_senior_level": "mid / senior", "director": "dyrektor", "executive": "dyrektor"}.get(poz, poz)]
        wynik.append(o)
    return wynik


def sr_szczegoly(o: Oferta, d: dict[str, Any]) -> Oferta:
    sek = (d.get("jobAd") or {}).get("sections") or {}
    o.zakonczona = d.get("active") is False
    o.aplikuj = {"rodzaj": "strona", "adres": d.get("applyUrl") or d.get("postingUrl") or o.url}
    bl: list[tuple[str, str]] = []
    for k in ("jobDescription", "qualifications", "additionalInformation"):
        t = (sek.get(k) or {}).get("text") or ""
        if not t:
            continue
        czesc = bloki(t)
        # Opis bez własnych nagłówków to obowiązki, kwalifikacje to wymagania
        if czesc and czesc[0][0] != "naglowek":
            czesc.insert(0, ("naglowek", {"jobDescription": "Zakres obowiązków", "qualifications": "Wymagania", "additionalInformation": "Oferujemy"}[k]))
        elif k == "qualifications" and czesc:
            czesc.insert(1, ("naglowek", "Wymagania"))
        bl += czesc
    return uzupelnij_z_blokow(o, bl)


def smartrecruiters(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    od = 0
    while True:
        d = z.pob.json(f"https://api.smartrecruiters.com/v1/companies/{f['id']}/postings?country={f.get('kraj', 'pl')}&limit=100&offset={od}", przegladarka="nie")
        lista = sr_lista(d, f["nazwa"])
        yield from lista
        od += len(lista)
        if not lista or od >= int(d.get("totalFound") or 0):
            return


# --- Phenom (PMI) ---
def phenom_lista(d: dict[str, Any], f: dict[str, Any]) -> list[Oferta]:
    wynik = []
    for j in ((d.get("refineSearch") or {}).get("data") or {}).get("jobs") or []:
        nr = str(j.get("jobSeqNo") or j.get("jobId") or "")
        miasta = j.get("multi_location") or [j.get("cityStateCountry") or j.get("city") or ""]
        miasta = miasta if isinstance(miasta, list) else [miasta]
        # Oferty wielokrajowe mają w polu city inne miasto, a Polskę w liście lokalizacji
        o = Oferta(url=f"{f['adres'].rstrip('/')}/gb/en/job/{nr}", portal_id=nr, tytul=czysc(j.get("title")), firma=f["nazwa"],
                   lokalizacja=czysc(next((m for m in miasta if re.search("warsz|warsaw", str(m), re.I)), miasta[0] if miasta else "")),
                   opublikowano=(j.get("postedDate") or "")[:10], skrot=czysc(j.get("descriptionTeaser")), kategoria_portalu=czysc(j.get("category")))
        wynik.append(o)
    return wynik


def phenom(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    od = 0
    while od < 300:
        d = z.pob.json(f"{f['adres'].rstrip('/')}/widgets", metoda="POST", json_body={
            "lang": "en_gb", "deviceType": "desktop", "country": "gb", "pageName": "search-results", "ddoKey": "refineSearch", "sortBy": "",
            "subsearch": "", "from": od, "jobs": True, "counts": True, "all_fields": ["category", "country", "state", "city", "type"], "size": 50,
            "clearAll": False, "jdsource": "facets", "isSliderEnable": False, "pageId": "page11", "siteType": "external", "keywords": "",
            "global": True, "selected_fields": {"country": [f.get("kraj", "Poland")]}, "locationData": {}})
        lista = phenom_lista(d, f)
        yield from lista
        od += 50
        if len(lista) < 50:
            return


# --- Clinch Talent (Lionbridge) ---
def clinch_lista(html: str, f: dict[str, Any]) -> list[Oferta]:
    wynik = []
    for tr in BeautifulSoup(html, "lxml").select("tr[data-job-url], tr[role=link]"):
        a = tr.select_one("a[href]")
        if not a:
            continue
        m = tr.select_one(".job-search-results-location")
        wynik.append(Oferta(url=urljoin(f["adres"], a["href"]), tytul=czysc(a.get_text(" ")), firma=f["nazwa"],
                            lokalizacja=czysc(m.get_text(" ")) if m else ""))
    return wynik


def clinch(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    for n in range(1, int(f.get("stron", 2)) + 1):
        lista = clinch_lista(z.pob.tekst(f["adres"] + ("" if n == 1 else f"?page={n}")), f)
        yield from (o for o in lista if o.lokalizacja)
        if len(lista) < 30:
            return


# --- eRecruiter (UNIQA, T-Mobile, PGL...): linki "Aplikuj" na stronie karier firmy ---
def erecruiter(z: "Firmy", f: dict[str, Any]) -> Iterator[Oferta]:
    html = z.pob.tekst(f["adres"])
    for u, _ in linki(html, r"erecruiter\.pl/Offer(\.aspx)?\?", f["adres"]):
        nr = re.search(r"oid=(\d+)", u, re.I)
        # Tytuł bywa poza linkiem; dokładny odczytają szczegóły
        yield Oferta(url=u, tytul="", firma=f["nazwa"], portal_id=nr.group(1) if nr else "")


def erecruiter_szczegoly(o: Oferta, html: str) -> Oferta:
    s = BeautifulSoup(html, "lxml")
    tytul = czysc(s.title.get_text() if s.title else "")       # "Stanowisko, Firma, Miasto"
    cz = [c.strip() for c in tytul.split(",")]
    if len(cz) >= 3:
        o.lokalizacja = o.lokalizacja or cz[-1]
        o.tytul = o.tytul or ", ".join(cz[:-2])
    o.tytul = o.tytul or tytul
    tekst = " ".join(t for _, t in bloki(html)[:60])
    m = re.search(r"Forma zatrudnienia:?\s*([^:]{3,60}?)(?=\s+(?:Czas pracy|Lokalizacja|Twoje|Tryb)|$)", tekst)
    if m:
        o.umowa = [czysc(m.group(1)).lower()]
    m = re.search(r"Czas pracy:?\s*([^:]{3,40}?)(?=\s+(?:Forma|Lokalizacja|Twoje|Tryb)|$)", tekst)
    if m:
        o.wymiar = [czysc(m.group(1)).lower()]
    o.aplikuj = {"rodzaj": "erecruiter", "adres": o.url}
    return uzupelnij_z_html(o, html)


SYSTEMY: dict[str, Callable[["Firmy", dict[str, Any]], Iterator[Oferta]]] = {
    "successfactors": successfactors, "workday": workday, "smartrecruiters": smartrecruiters,
    "phenom": phenom, "clinch": clinch, "erecruiter": erecruiter,
}


class Firmy(Zrodlo):
    klucz, nazwa = "firmy", "Strony karier firm"

    def lista(self) -> Iterator[Oferta]:
        self._systemy: dict[str, tuple[str, dict[str, Any]]] = {}
        for f in self.cfg.get("firmy") or []:
            system = f.get("system")
            if system not in SYSTEMY:
                self.uwagi.append(f"{f.get('nazwa')}: nieznany system „{system}” w config.yaml")
                continue
            if not (f.get("adres") or f.get("id")):
                continue        # firma czeka na adres strony karier; do tego czasu znajdujemy ją na Pracuj.pl
            try:
                for o in SYSTEMY[system](self, f):
                    o.zrodlo = "firmy"
                    self._systemy[o.url] = (system, f)
                    yield o
            except Exception as e:      # jedna strona karier nie zatrzymuje pozostałych
                log.warning("%s: %s", f.get("nazwa"), e)
                self.uwagi.append(f"{f.get('nazwa')}: {e}")

    def szczegoly(self, o: Oferta) -> Oferta:
        system, f = getattr(self, "_systemy", {}).get(o.url, ("", {}))
        if system == "successfactors":
            return o                    # RSS podaje pełną treść
        if system == "workday":
            host, api = _workday_api(f["adres"])
            return workday_szczegoly(o, self.pob.json(host + api + o.url[o.url.index("/job/"):]))
        if system == "smartrecruiters":
            return sr_szczegoly(o, self.pob.json(f"https://api.smartrecruiters.com/v1/companies/{f['id']}/postings/{o.portal_id}", przegladarka="nie"))
        if system == "erecruiter":
            return erecruiter_szczegoly(o, self.pob.tekst(o.url))
        return uzupelnij_z_html(o, self.pob.tekst(o.url))
