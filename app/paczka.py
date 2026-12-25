"""Paczka do wysłania: PDF, wiadomość i odpowiedzi do formularza. Wersja paczki to odcisk tego, co widzisz w podglądzie."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

from . import autorzy as podpisy
from . import cv as cvmod
from . import wiadomosc as wmod
from .config import Config
from .db import Baza
from .llm import LLM, BladLLM
from .mastercv import MasterCV
from .oferta import Oferta
from .pdf import DRUKARKA, html_cv, strony
from .text import jezyk as wykryj_jezyk

log = logging.getLogger("aplikator.paczka")
_ZAPIS = threading.RLock()      # wpis w bazie i plik PDF powstają razem, zawsze z tej samej wersji


def oferta_z_bazy(r: dict[str, Any]) -> Oferta:
    o = Oferta(url=r["adres"], tytul=r["tytul"], firma=r["firma"], lokalizacja=r["lokalizacja"], zrodlo=r["zrodlo"], portal_id=r["portal_id"],
               tryb=r["tryb"], umowa=r["umowa"], poziom=r["poziom"], wymiar=r["wymiar"], stawka=r["stawka"], jezyk=r["jezyk"],
               opublikowano=r["opublikowano"], wygasa=r["wygasa"], sekcje=r["sekcje"] or {}, fakty=r["fakty"] or {}, technologie=r["technologie"] or [],
               tresc=r["tresc"], aplikuj=r["aplikuj"] or {}, ma_szczegoly=True, kategoria=r["kategoria"], kategoria_portalu=r["kategoria_portalu"])
    return o


# (rozmiar pisma w pt, odstęp przed sekcją w mm), od najluźniejszego
UKLADY = [(9.5, 3.2), (9.3, 2.7), (9.0, 2.4)]


def _do_nazwy_pliku(x: str) -> str:
    x = x.translate(str.maketrans({"ł": "l", "Ł": "L"}))
    x = "".join(c for c in unicodedata.normalize("NFKD", x) if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]+", "_", x).strip("_")[:40].strip("_")


def nazwa_pliku(kto: str, firma: str) -> str:
    f = re.sub(r"\b(sp\.? ?z ?o\.? ?o\.?|s\.? ?a\.?|spółka.*|oddział w polsce|sp\.? ?k\.?)(?=\W|$)", "", firma or "", flags=re.I)
    return "_".join(x for x in ("CV", _do_nazwy_pliku(kto), _do_nazwy_pliku(f)) if x) + ".pdf"


def _limit(r: dict[str, Any]) -> int:
    return wmod.limit((r["aplikuj"] or {}).get("rodzaj", ""))


def _sprawdz_dlugosc(r: dict[str, Any], tresc: str) -> None:
    if (maks := _limit(r)) and (n := wmod.dlugosc(tresc)) > maks:
        raise ValueError(f"Pracuj.pl przyjmuje wiadomości do {maks} znaków, a ta ma {n}. Skróć ją")


def master(cfg: Config, baza: Baza) -> MasterCV:
    return MasterCV(cfg.katalog / "master_cv.yaml", baza.umiejetnosci())


def zmiesc_na_stronie(buduj) -> tuple[dict[str, Any], bytes]:
    """Skraca CV krok po kroku, aż zmieści się na jednej stronie A4."""
    doc: dict[str, Any] = {}
    pdf = b""
    for ciecie in range(cvmod.STOPNIE):
        doc = buduj(ciecie)
        for rozmiar, odstep in UKLADY[:2]:
            doc["druk"] = [rozmiar, odstep]
            kod = html_cv(doc, rozmiar, odstep)
            if DRUKARKA.miesci_sie(kod):
                pdf = DRUKARKA.drukuj(kod)
                if strony(pdf) == 1:
                    return doc, pdf
    return doc, pdf or DRUKARKA.drukuj(html_cv(doc, *UKLADY[-1]))


def drukuj_dokument(doc: dict[str, Any]) -> bytes:
    """Drukuje dokument po Twojej edycji; w razie potrzeby zmniejsza odstępy, treści nie rusza."""
    pdf = b""
    for rozmiar, odstep in (doc.get("druk") or UKLADY[0], *UKLADY[1:]):
        pdf = DRUKARKA.drukuj(html_cv(doc, rozmiar, odstep))
        doc["druk"] = [rozmiar, odstep]
        if strony(pdf) == 1:
            break
    return pdf


def wersja(doc: dict[str, Any], temat: str, wiadomosc: str, odpowiedzi: list[dict[str, Any]], pdf: bytes) -> str:
    h = hashlib.sha256()
    h.update(json.dumps([doc, temat, wiadomosc, odpowiedzi], ensure_ascii=False, sort_keys=True).encode())
    h.update(hashlib.sha256(pdf).digest())
    return h.hexdigest()[:32]


def dane_formularza(cfg: Config, rodzaj: str = "") -> list[dict[str, Any]]:
    """Dane, które trafią do formularza. Widzisz je w podglądzie i możesz poprawić w config.yaml."""
    d = cfg.dane_osobowe
    # Po zmianie adresu w formularzu Pracuj.pl nie pokazuje aplikacji w historii i nie wysyła o niej maili
    email = "adres Twojego konta na Pracuj.pl" if rodzaj == "pracuj" else d.get("email", "")
    pola = [("Imię i nazwisko", f"{d.get('imie', '')} {d.get('nazwisko', '')}".strip()), ("E-mail", email), ("Telefon", d.get("telefon", "")),
            ("Miejscowość", d.get("miasto", "")), ("LinkedIn", d.get("linkedin", "")), ("GitHub", d.get("github", "")),
            ("Dostępność", ", ".join(x for x in (d.get("dostepnosc", ""), d.get("wymiar", "")) if x))]
    return [{"pytanie": k, "odpowiedz": v} for k, v in pola if v] + [
        {"pytanie": "Zgoda na przetwarzanie danych w tej rekrutacji", "odpowiedz": "tak"},
        {"pytanie": "Zgody na przyszłe rekrutacje i w grupie firmy", "odpowiedz": "nie" if cfg.get("wysylka.zgody") == "wymagane" else "tak"},
        {"pytanie": "Zgody marketingowe (newsletter, reklamy)", "odpowiedz": "tak" if cfg.get("wysylka.zgody") == "wszystkie" else "nie"}]


def przygotuj(cfg: Config, baza: Baza, oid: int, llm: LLM | None = None, nadpisz: bool = True, podmien: str = "") -> dict[str, Any]:
    """Tworzy albo odświeża paczkę dla oferty. Z nadpisz=False (praca w tle) nie rusza paczki, która już jest, razem z Twoimi poprawkami.
    Z podmien=wersja zastępuje tylko tę wersję i tylko tekstem od modelu, a bez niego zostawia paczkę, jaka była."""
    if not nadpisz and (gotowa := baza.paczka(oid)):
        return gotowa
    r = baza.oferta(oid)
    if not r:
        raise ValueError("Nie ma takiej oferty")
    o, m = oferta_z_bazy(r), master(cfg, baza)
    jez = r["jezyk"] if r["jezyk"] in ("pl", "en") else wykryj_jezyk(r["tresc"] or r["tytul"])
    jez = jez if jez in ("pl", "en") else "pl"
    doc, pdf = zmiesc_na_stronie(lambda c: cvmod.uloz(o, m, jez, c))
    temat, tresc, autor = wmod.temat(o, m, jez), wmod.napisz(o, m, jez, r["kategoria"], _limit(r)), "reguly"
    cofniete: list[str] = []
    wiad: dict[str, str] = {}
    powod = ""
    if llm and llm.gotowy:
        try:
            nowy, wiad, cofniete = cvmod.zredaguj(json.loads(json.dumps(doc)), o, m, llm)
            autor = "llm"
            doc, pdf = _z_tekstami_modelu(doc, pdf, nowy, lambda c: cvmod.uloz(o, m, jez, c))
            if wiad:
                temat, tresc = wiad["temat"] or temat, wiad["wiadomosc"]
        except BladLLM as e:
            if podmien:
                raise
            blad = re.sub(r"^Model językowy nie odpowiedział poprawnie \((.*)\)$", r"\1", str(e))
            powod = f"{podpisy.NAZWY.get(llm.dostawca, 'Model językowy')} tym razem nie odpowiedział, więc tekst ułożył automat. Powód: {blad[:200]}"
            log.warning("CV dla „%s” bez modelu językowego: %s", r["tytul"], e)
    lista_brakow = list(dict.fromkeys(cvmod.braki(o, m) + [x for x in cofniete if x in cvmod.TERMINY and not m.zna(x)]))
    with _ZAPIS:
        gotowa = baza.paczka(oid)
        if gotowa and (not nadpisz or podmien and (autor != "llm" or gotowa["wersja"] != podmien)):
            return gotowa
        return zapisz(cfg, baza, r, doc, temat, tresc, lista_brakow, pdf, autor,
                      podpisy.ustal(doc, bool(wiad), m, r["kategoria"], llm.dostawca if llm else "", powod))


def _z_tekstami_modelu(doc: dict[str, Any], pdf: bytes, nowy: dict[str, Any], uloz) -> tuple[dict[str, Any], bytes]:
    """Wstawia do CV teksty od modelu. Gdy przez nie CV ma dwie strony, skraca listę punktów, a tekstów modelu nie wyrzuca."""
    bylo = {x["src"]: x["tekst"] for x in cvmod.teksty(doc)}
    zmienione = {x["src"]: x["tekst"] for x in cvmod.teksty(nowy) if x["tekst"] != bylo.get(x["src"])}
    if zmienione:
        def buduj(ciecie: int) -> dict[str, Any]:
            d = uloz(ciecie)
            for x in cvmod.teksty(d):
                x["tekst"] = zmienione.get(x["src"], x["tekst"])
            return d
        doc2, pdf2 = zmiesc_na_stronie(buduj)
        if strony(pdf2) == 1:
            doc, pdf = doc2, pdf2
    if nowy.get("wypadlo"):
        doc["wypadlo"] = nowy["wypadlo"]
    return doc, pdf


def przepisz(cfg: Config, baza: Baza, oid: int, llm: LLM) -> bool:
    """Zamienia CV ułożone regułami na zredagowane przez model. Rzuca BladLLM, gdy model nie odpowiada.
    Zwraca False także wtedy, gdy model odpowiedział, ale nic z tego nie przeszło kontroli treści."""
    p = baza.paczka(oid)
    if not p or p["autor"] != "reguly":
        return False
    nowa = przygotuj(cfg, baza, oid, llm, podmien=p["wersja"])
    return nowa["autor"] == "llm" and "model" in nowa["autorzy"]["kto"].values()


def oczysc(cfg: Config, baza: Baza, oid: int) -> bool:
    """Układa paczkę od nowa z Master CV, a z poprzedniej zostawia tylko te teksty modelu, które przechodzą dzisiejszą kontrolę.
    Nie pyta modelu, więc nic nie kosztuje. Twoich poprawek nie rusza."""
    r, p = baza.oferta(oid), baza.paczka(oid)
    if not r or not p or p["autor"] not in ("llm", "reguly") or r["wysylka"]:
        return False
    o, m, jez = oferta_z_bazy(r), master(cfg, baza), p["jezyk"]
    doc, pdf = zmiesc_na_stronie(lambda c: cvmod.uloz(o, m, jez, c))
    temat, tresc, autor, wiad = wmod.temat(o, m, jez), wmod.napisz(o, m, jez, r["kategoria"], _limit(r)), "reguly", ""
    if p["autor"] == "llm":
        nowy = json.loads(json.dumps(doc))
        ile, wiad = cvmod.przenies(p["cv"], nowy, p["wiadomosc"], o, m)
        if ile:
            autor = "llm"
            doc, pdf = _z_tekstami_modelu(doc, pdf, nowy, lambda c: cvmod.uloz(o, m, jez, c))
            if wiad:
                temat, tresc = p["temat"] or temat, wiad
    if (doc, temat, tresc) == (p["cv"], p["temat"], p["wiadomosc"]):
        return False
    with _ZAPIS:
        if (baza.paczka(oid) or {}).get("wersja") != p["wersja"]:
            return False                # w międzyczasie poprawiłeś albo wysłałeś tę ofertę
        zapisz(cfg, baza, r, doc, temat, tresc, cvmod.braki(o, m), pdf, autor, podpisy.ustal(doc, bool(wiad), m, r["kategoria"], LLM(cfg).dostawca))
    return True


def odswiez_formularze(cfg: Config, baza: Baza) -> int:
    """Po zmianie zasad wypełniania podgląd czekających ofert mówi to, co naprawdę pójdzie: adres, zgody i wiadomość mieszczącą się w limicie Pracuj.pl.
    Modelu nie pyta, CV i Twoich poprawek nie rusza."""
    m, n = master(cfg, baza), 0
    for r in baza.wiele("SELECT * FROM oferty WHERE status IN ('czeka_na_decyzje','do_recznego','blad') AND wysylka=''"):
        p = baza.paczka(r["id"])
        plik = cfg.dane_dir / p["pdf"] if p else None
        if not p or not plik.exists():
            continue
        kto, tresc = (p["autorzy"] or {}).get("kto", {}).get("wiadomosc", "automat"), p["wiadomosc"]
        if kto != "ty" and _limit(r) and wmod.dlugosc(tresc) > _limit(r):
            tresc = wmod.napisz(oferta_z_bazy(r), m, p["jezyk"], r["kategoria"], _limit(r)) if kto == "automat" else wmod.zmiesc(tresc, _limit(r))
        if tresc == p["wiadomosc"] and p["odpowiedzi"] == dane_formularza(cfg, (r["aplikuj"] or {}).get("rodzaj", "")):
            continue
        try:
            zapisz(cfg, baza, r, p["cv"], p["temat"], tresc, p["braki"], plik.read_bytes(), p["autor"], p["autorzy"] or {})
            n += 1
        except Exception as e:
            log.warning("Paczka %s: %s", r["id"], e)
    return n


def podpisz_stare(cfg: Config, baza: Baza) -> int:
    """Paczki z wersji sprzed podpisów dostają je na podstawie porównania z Master CV. Treści to nie zmienia i modelu nie pyta."""
    m, dostawca, n = master(cfg, baza), LLM(cfg).dostawca, 0
    for p in baza.wiele("SELECT p.*, o.kategoria FROM paczki p JOIN oferty o ON o.id=p.oferta_id WHERE COALESCE(p.autorzy, '{}') IN ('{}', '')"):
        try:
            baza.podpisz_paczke(p["oferta_id"], p["wersja"], podpisy.z_gotowej(p, m, p["kategoria"], dostawca))
            n += 1
        except Exception as e:
            log.warning("Podpis paczki %s: %s", p["oferta_id"], e)
    return n


def przygotuj_brakujace(cfg: Config, baza: Baza) -> int:
    """CV dla ofert z listy, które go jeszcze nie mają, np. po zamknięciu aplikacji w trakcie przygotowywania."""
    ids = [r["id"] for r in baza.wiele("SELECT id FROM oferty WHERE status='czeka_na_decyzje' AND id NOT IN (SELECT oferta_id FROM paczki) ORDER BY priorytet, punkty DESC, id DESC")]
    llm = LLM(cfg)
    for oid in ids:
        try:
            przygotuj(cfg, baza, oid, llm, nadpisz=False)
        except Exception as e:
            log.warning("CV dla oferty %s: %s", oid, e)
    return len(ids)


def zapisz(cfg: Config, baza: Baza, r: dict[str, Any], doc: dict[str, Any], temat: str, tresc: str, lista_brakow: list[str], pdf: bytes, autor: str, autorzy: dict[str, Any]) -> dict[str, Any]:
    kat = cfg.pdf_dir / str(r["id"])
    kat.mkdir(parents=True, exist_ok=True)
    plik = kat / nazwa_pliku(doc["naglowek"]["imie_nazwisko"], r["firma"])
    odp = dane_formularza(cfg, (r["aplikuj"] or {}).get("rodzaj", ""))
    p = {"wersja": wersja(doc, temat, tresc, odp, pdf), "jezyk": doc["jezyk"], "cv": doc, "temat": temat, "wiadomosc": tresc, "odpowiedzi": odp,
         "braki": lista_brakow, "pdf": str(plik.relative_to(cfg.dane_dir)), "autor": autor, "autorzy": autorzy}
    with _ZAPIS:
        baza.zapisz_paczke(r["id"], p)     # najpierw baza: odmówi, jeśli trwa wysyłka
        plik.write_bytes(pdf)
    return p


def edytuj(cfg: Config, baza: Baza, oid: int, zmiany: dict[str, str]) -> dict[str, Any]:
    """Zapisuje Twoje poprawki: {"wiadomosc": ..., "temat": ..., "cv:biuro.it": ...}."""
    r, p = baza.oferta(oid), baza.paczka(oid)
    if not r or not p:
        raise ValueError("Ta oferta nie ma jeszcze przygotowanego CV")
    doc, temat, tresc = p["cv"], p["temat"], p["wiadomosc"]
    moje = []
    for k, v in zmiany.items():
        moje.append(k.removeprefix("cv:"))
        if k == "wiadomosc":
            tresc = v.replace("\r\n", "\n").strip()
            _sprawdz_dlugosc(r, tresc)
        elif k == "temat":
            temat = " ".join(v.split())[:200]
        elif k.startswith("cv:"):
            if not cvmod.zmien_tekst(doc, k[3:], v):
                raise ValueError("Nie ma takiego fragmentu CV")
        else:
            raise ValueError(f"Nieznane pole: {k}")
    return zapisz(cfg, baza, r, doc, temat, tresc, p["braki"], drukuj_dokument(doc), "edycja", podpisy.po_edycji(p["autorzy"] or {}, moje))


def dopisz_umiejetnosc(cfg: Config, baza: Baza, oid: int, nazwa: str, stan: str) -> dict[str, Any]:
    """„Znam to” dopisuje umiejętność do gotowego CV, „Chcę się nauczyć” zdanie do wiadomości. Twoje poprawki zostają."""
    r, p = baza.oferta(oid), baza.paczka(oid)
    if not r or not p:
        raise ValueError("Ta oferta nie ma jeszcze przygotowanego CV")
    doc, tresc, jez = p["cv"], p["wiadomosc"], p["jezyk"]
    if stan == "znam":
        um = next((x for x in doc["sekcje"] if x["id"] == "umiejetnosci"), None)
        if um:
            grupa = next((g for g in um["pozycje"] if g["src"] == "um.dodane"), None)
            if grupa is None:
                grupa = {"src": "um.dodane", "nazwa": cvmod.TYTULY[jez]["dodane"], "tekst": ""}
                um["pozycje"].insert(max(0, len(um["pozycje"]) - 1), grupa)
            if nazwa not in grupa["tekst"].split(", "):
                grupa["tekst"] = ", ".join(x for x in (grupa["tekst"], nazwa) if x)
    elif stan == "ucze_sie":
        if _limit(r) and (p["autorzy"] or {}).get("kto", {}).get("wiadomosc", "automat") == "automat":
            tresc = wmod.napisz(oferta_z_bazy(r), master(cfg, baza), jez, r["kategoria"], _limit(r))      # automat sam zrobi miejsce na to zdanie
        else:
            tresc = wmod.dopisz_nauke(tresc, nazwa, jez)
            _sprawdz_dlugosc(r, tresc)
    pdf = drukuj_dokument(doc)
    return zapisz(cfg, baza, r, doc, p["temat"], tresc, [x for x in p["braki"] if x != nazwa], pdf, p["autor"], p["autorzy"] or {})


def sprawdz_pdf(cfg: Config, p: dict[str, Any]) -> Path:
    """Tuż przed wysłaniem: plik na dysku musi być dokładnie tym z zatwierdzonej wersji."""
    plik = cfg.dane_dir / p["pdf"]
    if not plik.exists() or wersja(p["cv"], p["temat"], p["wiadomosc"], p["odpowiedzi"], plik.read_bytes()) != p["wersja"]:
        raise ValueError("Plik CV różni się od zatwierdzonego podglądu. Przygotuj CV ponownie")
    return plik
