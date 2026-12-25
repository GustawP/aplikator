"""Przebieg szukania: zbierz oferty, odfiltruj, pobierz szczegóły, oceń, przygotuj CV i powiadom.

Ten moduł niczego nie wysyła. Wysyłkę uruchamia wyłącznie przycisk „Wyślij” (app/web/serwer.py).
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Any

from . import porzadki
from .analiza import uporzadkuj
from .config import Config
from .db import WYSLANE, Baza, ZlaZmiana
from .filtry import STAZ, Wynik, ocen
from .llm import LLM, BladLLM
from .oferta import Oferta, adres_pracuj, kanoniczny
from .paczka import oczysc, przepisz, przygotuj
from .pobieranie import BladPobierania, Pobieracz, PotrzebnaInterwencja
from .powiadomienia import powiadom
from .sources import wszystkie
from .sources.inne import AlertyMail
from .text import norm

log = logging.getLogger("aplikator.pipeline")
_TRWA = threading.Lock()
POSTEP: dict[str, Any] = {"trwa": False, "rodzaj": "", "opis": "", "zrodlo": ""}
DOSC = threading.Event()        # przycisk „Zatrzymaj” przy przepisywaniu CV
KONTROLA = "1"                  # po zmianie zasad kontroli treści gotowe CV sprawdzają się raz jeszcze


def szukaj(cfg: Config, baza: Baza, tylko: list[str] | None = None, pobieracz: Pobieracz | None = None, z_cv: bool = True) -> dict[str, Any]:
    """Jeden przebieg po wszystkich włączonych źródłach. Awaria źródła nie zatrzymuje pozostałych."""
    if not _TRWA.acquire(blocking=False):
        return {"juz_trwa": True}
    pid = baza.przebieg("szukanie")
    wynik: dict[str, Any] = {"nowe": 0, "odfiltrowane": 0, "znane": 0, "zrodla": {}, "bledy": [], "interwencje": []}
    llm = LLM(cfg)
    nowe_id: list[int] = []
    POSTEP.update(trwa=True, rodzaj="szukanie", opis="Zaczynam szukanie", zrodlo="")
    try:
        AlertyMail.do_wczytania = _alerty(cfg, baza)
        with (pobieracz or Pobieracz(cfg)) as pob:
            for klucz, klasa in wszystkie().items():
                ust = cfg.get(f"zrodla.{klucz}", {}) or {}
                if (tylko and klucz not in tylko) or (not tylko and not ust.get("wlaczone", False)):
                    continue
                st = wynik["zrodla"].setdefault(klasa.nazwa, {"znalezione": 0, "nowe": 0, "uwagi": []})
                POSTEP.update(opis=f"Przeglądam: {klasa.nazwa}", zrodlo=klasa.nazwa)
                zr = klasa(cfg, pob)
                try:
                    _zrodlo(cfg, baza, zr, st, wynik, llm, nowe_id)
                except PotrzebnaInterwencja as e:
                    log.warning("%s: %s", klasa.nazwa, e)
                    wynik["interwencje"].append({"zrodlo": klasa.nazwa, "opis": str(e), "adres": e.adres})
                except Exception as e:
                    log.warning("%s: %s", klasa.nazwa, e, exc_info=not isinstance(e, BladPobierania))
                    wynik["bledy"].append(f"{klasa.nazwa}: {e}")
                st["uwagi"] = zr.uwagi
        if z_cv:
            # Od najlepszych: darmowy limit lepszego modelu starcza na około 20 CV dziennie
            kolejno = [r["id"] for r in baza.wiele(f"SELECT id FROM oferty WHERE id IN ({','.join('?' * len(nowe_id))}) ORDER BY priorytet, punkty DESC, id DESC", *nowe_id)]
            for i, oid in enumerate(kolejno, 1):
                POSTEP.update(opis=f"Przygotowuję CV {i} z {len(nowe_id)}")
                try:
                    przygotuj(cfg, baza, oid, llm, nadpisz=False)
                except Exception as e:
                    log.warning("CV dla oferty %s: %s", oid, e)
                    wynik["bledy"].append(f"CV dla „{(baza.oferta(oid) or {}).get('tytul', oid)}”: {e}")
        porzadki.wygasle(baza)
        if nowe_id:
            _powiadom_o_nowych(cfg, baza, nowe_id)
        porzadki.przypomnij_o_terminach(cfg, baza)
        for i in wynik["interwencje"]:
            powiadom(cfg, f"{i['zrodlo']}: {i['opis']}. Otwórz aplikację i kliknij „Otwórz w przeglądarce”.")
        return wynik
    finally:
        baza.koniec_przebiegu(pid, wynik)
        POSTEP.update(trwa=False, rodzaj="", opis="", zrodlo="")
        _TRWA.release()


def oczysc_cv(cfg: Config, baza: Baza) -> int:
    """Jednorazowo po aktualizacji: gotowe CV przechodzą nową kontrolę treści. Najpierw te, których nabór zaraz się kończy."""
    if baza.wez("kontrola_tresci") == KONTROLA or not _TRWA.acquire(blocking=False):
        return 0
    n = 0
    try:
        ids = [r["id"] for r in baza.wiele("""SELECT o.id FROM oferty o JOIN paczki p ON p.oferta_id=o.id
            WHERE o.status IN ('czeka_na_decyzje','do_recznego','blad') AND p.autor IN ('llm','reguly') ORDER BY o.wygasa='', o.wygasa, o.priorytet, o.punkty DESC""")]
        for i, oid in enumerate(ids, 1):
            POSTEP.update(trwa=True, rodzaj="kontrola", opis=f"Sprawdzam gotowe CV: {i} z {len(ids)}", zrodlo="")
            try:
                n += oczysc(cfg, baza, oid)
            except Exception as e:
                log.warning("Kontrola CV do oferty %s: %s", oid, e)
        baza.ustaw("kontrola_tresci", KONTROLA)
        return n
    finally:
        POSTEP.update(trwa=False, rodzaj="", opis="", zrodlo="")
        _TRWA.release()


def do_przepisania(baza: Baza) -> list[int]:
    """Czekające oferty z CV ułożonym regułami, od najpilniejszych. CV z Twoimi poprawkami i te od modelu zostają."""
    return [r["id"] for r in baza.wiele("""SELECT o.id FROM oferty o JOIN paczki p ON p.oferta_id=o.id
        WHERE o.status='czeka_na_decyzje' AND o.wysylka='' AND p.autor='reguly'
        ORDER BY (o.wygasa<>'' AND substr(o.wygasa, 1, 10) <= date('now', 'localtime', '+3 day')) DESC, o.priorytet, o.punkty DESC, o.id DESC""")]


def przepisz_cv(cfg: Config, baza: Baza, llm: LLM | None = None, rownolegle: int = 3) -> dict[str, Any]:
    """Model redaguje CV i wiadomości do czekających ofert. Uruchamia to tylko przycisk na liście i niczego to nie wysyła."""
    if not _TRWA.acquire(blocking=False):
        return {"juz_trwa": True}
    DOSC.clear()
    pid = baza.przebieg("cv")
    llm = llm or LLM(cfg, recznie=True)
    ids = do_przepisania(baza)
    w: dict[str, Any] = {"wszystkie": len(ids), "przepisane": 0, "bez_zmian": 0, "przerwane": ""}
    kolejka, blokada, z_rzedu = iter(ids), threading.Lock(), 0
    POSTEP.update(trwa=True, rodzaj="cv", opis="Zaczynam przepisywać CV", zrodlo="")

    def pracuj() -> None:
        nonlocal z_rzedu
        while not DOSC.is_set():
            with blokada:
                oid = next(kolejka, None)
            if oid is None:
                return
            blad, zmienione = "", False
            try:
                zmienione = przepisz(cfg, baza, oid, llm)
            except (BladLLM, ZlaZmiana) as e:
                blad = str(e)
            except Exception as e:
                blad = f"{type(e).__name__}: {e}"
            with blokada:
                if blad:
                    log.warning("Przepisywanie CV do oferty %s: %s", oid, blad)
                z_rzedu = z_rzedu + 1 if blad else 0
                w["przepisane" if zmienione else "bez_zmian"] += 1
                POSTEP.update(opis=f"Przepisuję CV: {w['przepisane'] + w['bez_zmian']} z {len(ids)}")
                if blad and not w["przerwane"] and (powod := llm.stoi() or (blad if z_rzedu >= 6 else "")):
                    w["przerwane"] = powod          # bez działającego modelu nie ma sensu pytać o kolejne oferty
                    DOSC.set()
    try:
        watki = [threading.Thread(target=pracuj, name=f"cv-{i}", daemon=True) for i in range(max(1, min(rownolegle, len(ids))))]
        for x in watki:
            x.start()
        for x in watki:
            x.join()
        return w
    finally:
        baza.koniec_przebiegu(pid, w)
        POSTEP.update(trwa=False, rodzaj="", opis="", zrodlo="")
        _TRWA.release()


def _zrodlo(cfg: Config, baza: Baza, zr: Any, st: dict[str, Any], wynik: dict[str, Any], llm: LLM, nowe_id: list[int]) -> None:
    limit = int(cfg.get("szukanie.limit_szczegolow", 40))
    alert = ""          # link z maila uznajemy za przeczytany dopiero po obsłużeniu, a nie gdy zabrakło limitu
    for o in zr.lista():
        if alert:
            _zuzyj_alert(baza, alert)
        alert = o.url if zr.klucz == "alerty_mail" else ""
        st["znalezione"] += 1
        if not o.url:
            continue
        znana = baza.znajdz_url(o.url)
        if znana:
            baza.widziana(znana["id"])
            wynik["znane"] += 1
            continue
        if o.tytul and o.firma and _powtorka(baza, o, wynik):
            continue
        w = ocen(o, cfg) if o.tytul else Wynik(True)
        if not w.przeszla:
            baza.dodaj(o, "odfiltrowana", powod=w.powod, wynik=w)
            wynik["odfiltrowane"] += 1
            continue
        if not o.ma_szczegoly or zr.klucz == "alerty_mail":
            if limit <= 0:
                zr.uwagi.append("Limit szczegółów na jeden przebieg, reszta przy następnym szukaniu")
                alert = ""
                break
            limit -= 1
            try:
                o = zr.szczegoly(o)
            except PotrzebnaInterwencja:
                raise
            except Exception as e:      # jedno zepsute ogłoszenie nie psuje całego źródła
                log.info("%s: %s", o.url, e)
                if "429" in str(e):
                    zr.uwagi.append(f"{zr.nazwa} ogranicza liczbę zapytań. Resztę ofert odczytam przy następnym szukaniu")
                    alert = ""
                    break
                zr.uwagi.append(f"Nie udało się odczytać „{o.tytul or o.url}”: {e}")
                continue
            if _powtorka(baza, o, wynik):
                continue
        w = ocen(o, cfg)
        o.kategoria = w.kategoria
        if w.przeszla:
            w = uporzadkuj(o, w, llm)
        if not w.przeszla:
            baza.dodaj(o, "odfiltrowana", powod=w.powod, wynik=w)
            wynik["odfiltrowane"] += 1
            continue
        oid = baza.dodaj(o, "czeka_na_decyzje", wynik=w, opis=f"Znaleziona w: {zr.nazwa}")
        nowe_id.append(oid)
        st["nowe"] += 1
        wynik["nowe"] += 1
    if alert:
        _zuzyj_alert(baza, alert)


def _alerty(cfg: Config, baza: Baza) -> list[tuple[str, str, str]]:
    """Linki z alertów, których jeszcze nie czytaliśmy: tylko świeże, najpierw staże, potem od najnowszych."""
    od = (datetime.now() - timedelta(days=int(cfg.get("zrodla.alerty_mail.maks_dni", 14)))).isoformat(timespec="seconds")
    with baza.tx() as c:
        c.execute("UPDATE alerty SET wczytany=1 WHERE wczytany=0 AND czas<?", (od,))
    swieze: dict[str, dict[str, Any]] = {}
    for a in baza.wiele("SELECT * FROM alerty WHERE wczytany=0 ORDER BY czas DESC"):
        swieze.setdefault(kanoniczny(a["url"]), a)          # ten sam link przychodzi w wielu mailach
    kolejno = sorted(swieze.values(), key=lambda a: not STAZ.search(norm(a["tytul"] or "")))
    return [(adres_pracuj(a["url"]) or a["url"], a["tytul"] or "", a["firma"] or "") for a in kolejno]


def _zuzyj_alert(baza: Baza, url: str) -> None:
    klucz = kanoniczny(url)
    with baza.tx() as c:
        zuzyte = [r["url"] for r in c.execute("SELECT url FROM alerty WHERE wczytany=0") if kanoniczny(r["url"]) == klucz]
        c.executemany("UPDATE alerty SET wczytany=1 WHERE url=?", [(u,) for u in zuzyte])


def _oferta_z_adresu(cfg: Config, adres: str, o: Oferta | None = None) -> Oferta:
    o = o or Oferta(url=adres_pracuj(adres) or adres, tytul="", zrodlo="adresy")
    with Pobieracz(cfg) as pob:
        return AlertyMail(cfg, pob).szczegoly(o)


def dodaj_z_adresu(cfg: Config, baza: Baza, adres: str) -> int:
    """Oferta z wklejonego linku trafia na listę zawsze, a filtr dopisuje tylko uwagi."""
    try:
        o = _oferta_z_adresu(cfg, adres)
    except BladPobierania as e:
        raise ValueError(f"Nie udało się odczytać tej strony: {e}") from e
    if not o.tytul or len(o.tresc) < 80:
        raise ValueError("Pod tym adresem nie widzę treści ogłoszenia")
    o.zrodlo = "pracuj" if "pracuj.pl" in adres else "adresy"
    w = ocen(o, cfg)
    if not w.przeszla:
        w.ryzyka.append(w.powod)
        w.priorytet = w.priorytet or 2
    o.kategoria = w.kategoria
    if w.przeszla:
        w2 = uporzadkuj(o, w, LLM(cfg))
        w = w2 if w2.przeszla else w
    return baza.dodaj(o, "czeka_na_decyzje", wynik=w, opis="Dodana z linku")


def odswiez(cfg: Config, baza: Baza, oid: int) -> None:
    """Dociąga szczegóły ogłoszenia, jeśli zapisano je tylko z listy."""
    r = baza.oferta(oid)
    if not r or r["tresc"]:
        return
    o = _oferta_z_adresu(cfg, r["adres"], Oferta(url=r["adres"], tytul=r["tytul"], firma=r["firma"], lokalizacja=r["lokalizacja"], zrodlo=r["zrodlo"],
                                                umowa=r["umowa"], poziom=r["poziom"], stawka=r["stawka"], tryb=r["tryb"]))
    w = ocen(o, cfg)
    baza.zapisz_pola(oid, sekcje=o.sekcje, fakty=o.fakty, tresc=o.tresc, technologie=o.technologie, jezyk=o.jezyk, stawka=o.stawka, umowa=o.umowa,
                     aplikuj=o.aplikuj, kategoria=w.kategoria, priorytet=w.priorytet or 2, punkty=w.punkty, ryzyka=w.ryzyka, za=w.za)


def _powtorka(baza: Baza, o: Oferta, wynik: dict[str, Any]) -> bool:
    """Ta sama oferta z innego portalu albo wystawiona ponownie. Dopisuje link i nie proponuje jej drugi raz."""
    zn = baza.znajdz_odcisk(o.odcisk) or baza.znajdz_to_samo(o)
    if not zn:
        return False
    if zn["status"] == "odfiltrowana" and zn["zrodlo"] != o.zrodlo:
        # Na innym portalu mogło brakować umowy albo miejsca, więc nowe ogłoszenie oceniamy od nowa
        return False
    if zn["status"] == "odfiltrowana" and zn["powod"].startswith("Nabór skończył się"):
        return False        # nowy nabór na to samo stanowisko, a Ty nie podjąłeś jeszcze decyzji
    baza.dodaj_link(zn["id"], o.url, o.zrodlo)
    baza.widziana(zn["id"])
    wynik["znane"] += 1
    if zn["status"] in WYSLANE:
        log.info("Pomijam „%s” (%s): aplikacja już wysłana", o.tytul, o.firma)
    return True


def _powiadom_o_nowych(cfg: Config, baza: Baza, ids: list[int]) -> None:
    oferty = sorted((baza.oferta(i) or {} for i in ids), key=lambda r: -r.get("punkty", 0))
    linie = [f"• {r['tytul']}, {r['firma']}" + (f" ({r['stawka']})" if r["stawka"] else "") for r in oferty[:8]]
    n = len(ids)
    slowo = "nowa oferta czeka" if n == 1 else "nowe oferty czekają" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "nowych ofert czeka"
    powiadom(cfg, f"{n} {slowo} na decyzję:\n" + "\n".join(linie) + ("\n…" if n > 8 else "") + f"\nhttp://127.0.0.1:{cfg.port}")
