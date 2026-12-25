"""Porządki na liście: wygasłe nabory, powtórki z różnych portali, ponowna ocena po zmianie filtrów i przypomnienia o terminach.

Ten moduł niczego nie wysyła i nie zmienia statusów wysłanych aplikacji.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, timedelta
from typing import Any

from .config import Config
from .db import WYSLANE, Baza
from .filtry import _data, ocen, wymaga_studenta
from .oferta import adres_pracuj, prawie_ten_sam_tytul, ta_sama_firma, to_samo_ogloszenie, wspolna_tresc

log = logging.getLogger("aplikator.porzadki")

PRZYWROCONA = "Przywrócona na listę"        # Twoja decyzja: takiej oferty porządki już nie zdejmują
# Podbij po zmianie reguł w filtry.py: odfiltrowane oferty zostaną ocenione od nowa
WERSJA_FILTRA = 3


def przy_starcie(cfg: Config, baza: Baza) -> None:
    wersja = int(baza.wez("wersja_danych") or 0)
    if wersja < 3:
        _uzupelnij_status_studenta(baza)
        polacz_powtorki(baza)
    if wersja < 4:
        from .paczka import podpisz_stare
        podpisz_stare(cfg, baza)
        # Do wersji 1.3 wysyłka na Pracuj.pl stawała na logowaniu, zanim cokolwiek poszło, więc takie oferty wracają do decyzji
        for r in baza.wiele("SELECT id FROM oferty WHERE status='blad' AND json_extract(aplikuj, '$.rodzaj')='pracuj' AND powod LIKE 'Nie udało się otworzyć lub wypełnić formularza (TimeoutError)%'"):
            baza.status(r["id"], "czeka_na_decyzje", "Wróciła na listę: wysyłka stanęła na logowaniu do Pracuj.pl i nic nie poszło", powod="")
    if wersja < 7:
        from .paczka import odswiez_formularze
        odswiez_formularze(cfg, baza)
    if wersja < 6:
        # W wersji 1.5.0 otwarte okno logowania blokowało przeglądarkę aplikacji: nic nie wyszło, więc takie oferty wracają do decyzji
        for r in baza.wiele("SELECT id FROM oferty WHERE status='blad' AND powod LIKE 'Nie udało się otworzyć strony z formularzem (BladPobierania)%'"):
            baza.status(r["id"], "czeka_na_decyzje", "Wróciła na listę: przeglądarka aplikacji się nie otworzyła i nic nie poszło", powod="")
    if wersja < 7:
        # Do wersji 1.5 okno aplikacji zatrzymywało się na stronie sprawdzającej, czy to człowiek. Teraz takie formularze otwierają się w Twojej przeglądarce
        for r in baza.wiele("SELECT id FROM oferty WHERE status='do_recznego' AND powod LIKE 'Nie rozpoznałem przycisku wysyłającego%'"):
            baza.status(r["id"], "czeka_na_decyzje", "Wróciła na listę: formularz otworzy się teraz w Twojej przeglądarce. Do tej pory nic nie poszło", powod="")
    if wersja < 8:
        from .mail.monitor import dopasuj_zalegle
        dopasuj_zalegle(baza)
    if wersja < 9:
        _napraw_adresy(baza)
        baza.ustaw("wersja_danych", "9")
    przelicz_odfiltrowane(cfg, baza)
    wygasle(baza)


def _napraw_adresy(baza: Baza) -> None:
    """Do wersji 1.7.1 oferty z maili miały adres z samym numerem, a pod takim Pracuj.pl pokazuje ogólną listę.
    Odnośnik nie otwierał więc ogłoszenia, a ofert z alertów nie dało się odczytać: te, których nie ma na liście, wracają do wczytania."""
    with baza.tx() as c:
        for tabela in ("oferty", "linki"):
            for r in c.execute(f"SELECT rowid AS nr, adres FROM {tabela} WHERE adres LIKE '%pracuj.pl/praca/oferta,%'").fetchall():
                c.execute(f"UPDATE {tabela} SET adres=? WHERE rowid=?", (adres_pracuj(r["adres"]) or r["adres"], r["nr"]))
    nieznane = [(a["url"],) for a in baza.wiele("SELECT url FROM alerty WHERE wczytany=1 AND url LIKE '%pracuj.pl/praca/oferta,%'") if not baza.znajdz_url(a["url"])]
    with baza.tx() as c:
        c.executemany("UPDATE alerty SET wczytany=0 WHERE url=?", nieznane)


def _przywrocone(baza: Baza) -> set[int]:
    return {r["oferta_id"] for r in baza.wiele("SELECT DISTINCT oferta_id FROM historia WHERE opis=?", PRZYWROCONA)}


def _uzupelnij_status_studenta(baza: Baza) -> None:
    from .paczka import oferta_z_bazy
    for r in baza.wiele("SELECT * FROM oferty WHERE status IN ('czeka_na_decyzje','do_recznego','blad') AND tresc<>''"):
        zdanie = wymaga_studenta(oferta_z_bazy(r))
        if zdanie:
            baza.zapisz_pola(r["id"], fakty={**(r["fakty"] or {}), "student": zdanie})


def wygasle(baza: Baza, dzis: date | None = None) -> int:
    """Oferty bez decyzji, których nabór się skończył, schodzą z listy."""
    dzis, zostaja, n = dzis or date.today(), _przywrocone(baza), 0
    for r in baza.wiele("SELECT id, wygasa FROM oferty WHERE status='czeka_na_decyzje' AND wysylka='' AND wygasa<>''"):
        d = _data(r["wygasa"])
        if d and d < dzis and r["id"] not in zostaja:
            baza.status(r["id"], "odfiltrowana", f"Nabór skończył się {d:%d.%m.%Y}", powod=f"Nabór skończył się {d:%d.%m.%Y}")
            n += 1
    return n


def _ranga(r: dict[str, Any]) -> tuple[int, int, int]:
    """Która z dwóch powtórek zostaje: z Twoimi poprawkami, potem ta, którą aplikacja wyśle sama, potem starsza."""
    return (r["autor"] == "edycja", (r["aplikuj"] or {}).get("rodzaj") in ("pracuj", "erecruiter", "email"), -r["id"])


def _ta_sama(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["klucz_tytulu"] == b["klucz_tytulu"]:
        return to_samo_ogloszenie(a["firma"], a["tresc"], b["firma"], b["tresc"])
    return a["zrodlo"] != b["zrodlo"] and prawie_ten_sam_tytul(a["tytul"], b["tytul"]) and ta_sama_firma(a["firma"], b["firma"]) and (wspolna_tresc(a["tresc"], b["tresc"]) or 0) >= 0.7


def polacz_powtorki(baza: Baza) -> int:
    """To samo ogłoszenie pod różnymi nazwami firmy zostaje na liście raz. Nie wraca też to, na co już aplikowałeś albo co odrzuciłeś."""
    from .sources import wszystkie
    nazwy = {k: v.nazwa for k, v in wszystkie().items()} | {"poczta": "poczty"}
    pola = "o.id, o.tytul, o.firma, o.tresc, o.status, o.zrodlo, o.adres, o.klucz_tytulu, o.aplikuj, p.autor"
    czekaja = baza.wiele(f"SELECT {pola} FROM oferty o LEFT JOIN paczki p ON p.oferta_id=o.id WHERE o.status='czeka_na_decyzje' AND o.wysylka='' ORDER BY o.id")
    wszystkie_oferty = baza.wiele(f"SELECT {pola} FROM oferty o LEFT JOIN paczki p ON p.oferta_id=o.id WHERE o.status<>'odfiltrowana'")
    zostaja, zdjete = _przywrocone(baza), set()
    for r in czekaja:
        if r["id"] in zostaja or r["id"] in zdjete:
            continue
        for i in wszystkie_oferty:
            if i["id"] == r["id"] or i["id"] in zdjete or not _ta_sama(r, i):
                continue
            skad = nazwy.get(i["zrodlo"], i["zrodlo"])
            if i["status"] in WYSLANE:
                powod = "Ta sama oferta, na którą już aplikowałeś"
            elif i["status"] == "nie_wysylaj":
                powod = f"Ta sama oferta z {skad} została przez Ciebie odrzucona"
            elif i["status"] == "czeka_na_decyzje" and _ranga(i) < _ranga(r):
                continue            # zostaje ta, a tamta zejdzie z listy w swojej kolejce
            else:
                powod = f"Powtórka: ta sama oferta jest już na liście z {skad}"
            baza.status(r["id"], "odfiltrowana", powod, powod=powod)
            baza.dodaj_link(i["id"], r["adres"], r["zrodlo"])
            zdjete.add(r["id"])
            break
    return len(zdjete)


def przelicz_odfiltrowane(cfg: Config, baza: Baza, dzis: date | None = None) -> int:
    """Po zmianie filtrów w config.yaml albo w nowej wersji aplikacji ocenia odrzucone oferty jeszcze raz."""
    from .paczka import oferta_z_bazy
    podpis = hashlib.sha1(json.dumps([WERSJA_FILTRA, cfg.get("filtry", {})], sort_keys=True, default=str).encode()).hexdigest()
    if baza.wez("podpis_filtrow") == podpis:
        return 0
    n = 0
    for r in baza.wiele("SELECT * FROM oferty WHERE status='odfiltrowana'"):
        if r["powod"].startswith(("Powtórka", "Ta sama oferta", "Nabór skończył się")):
            continue
        o = oferta_z_bazy(r)
        o.ma_szczegoly = bool(r["tresc"])
        o.zdalna = r["tryb"] == "praca zdalna"
        w = ocen(o, cfg, dzis)
        if not w.przeszla:
            continue
        if not r["tresc"]:
            # Znana tylko z listy portalu: zapominamy ją, a następne szukanie wczyta ją od nowa razem z treścią
            with baza.tx() as c:
                c.execute("DELETE FROM oferty WHERE id=?", (r["id"],))
            continue
        ta_sama = next((i for i in baza.wiele("SELECT id, firma, tresc FROM oferty WHERE klucz_tytulu=? AND id<>? AND status<>'odfiltrowana'", r["klucz_tytulu"], r["id"])
                        if to_samo_ogloszenie(r["firma"], r["tresc"], i["firma"], i["tresc"])), None)
        if ta_sama:
            continue
        baza.zapisz_pola(r["id"], kategoria=w.kategoria, priorytet=w.priorytet, punkty=w.punkty, za=w.za, ryzyka=w.ryzyka, fakty=o.fakty)
        baza.status(r["id"], "czeka_na_decyzje", "Wróciła na listę po zmianie filtrów", powod="")
        n += 1
    baza.ustaw("podpis_filtrow", podpis)
    if n:
        log.info("Po zmianie filtrów na listę wróciło ofert: %s", n)
    return n


def przypomnij_o_terminach(cfg: Config, baza: Baza, dzis: date | None = None) -> int:
    """Raz dziennie: oferty bez decyzji, których nabór kończy się dziś albo jutro."""
    from .powiadomienia import powiadom
    dzis = dzis or date.today()
    if baza.wez("terminy_przypomniane") == dzis.isoformat():
        return 0
    baza.ustaw("terminy_przypomniane", dzis.isoformat())
    pilne = []
    for r in baza.wiele("SELECT tytul, firma, wygasa FROM oferty WHERE status='czeka_na_decyzje' AND wygasa<>'' ORDER BY wygasa, punkty DESC"):
        d = _data(r["wygasa"])
        if d and dzis <= d <= dzis + timedelta(days=1):
            pilne.append(f"• {'dziś' if d == dzis else 'jutro'}: {r['tytul']}, {r['firma']}")
    if pilne:
        powiadom(cfg, "Kończy się nabór:\n" + "\n".join(pilne[:10]) + ("\n…" if len(pilne) > 10 else ""))
    return len(pilne)
