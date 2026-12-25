"""Łączy maile z aplikacjami i aktualizuje statusy."""
from __future__ import annotations

import logging
import re
import threading
from difflib import SequenceMatcher
from typing import Any

from ..config import Config
from ..db import STATUSY, WYSLANE, Baza, teraz
from ..oferta import Oferta, adres_pracuj, kanoniczny, klucz_firmy, klucz_stanowiska, odcisk
from ..porzadki import polacz_powtorki
from ..powiadomienia import powiadom
from ..text import skroc
from .klasyfikacja import Mail, Rozpoznanie, interesujacy, rozpoznaj, tekst_maila
from .klient import BladPoczty, klient, od_kiedy

log = logging.getLogger("aplikator.poczta")
_TRWA = threading.Lock()

# Status nie cofa się: późniejsze „dostarczona” nie zmieni „obejrzana”
RANGA = {"wyslana": 0, "dostarczona": 1, "obejrzana": 2, "nabor_zamkniety": 3, "wymaga_dzialania": 4, "odmowa": 5}


def sprawdz(cfg: Config, baza: Baza, zrodlo: Any = None) -> dict[str, Any]:
    """Jedno sprawdzenie skrzynki. Pierwsze wczytuje historię od daty z config.yaml."""
    if not _TRWA.acquire(blocking=False):
        return {"juz_trwa": True}
    k = zrodlo or klient(cfg)
    if k is None:
        _TRWA.release()
        return {"brak_dostepu": True}
    pid = baza.przebieg("poczta")
    wynik: dict[str, Any] = {"maile": 0, "zmiany": 0, "dodane": 0, "do_sprawdzenia": 0, "linki": 0, "blad": ""}
    start = teraz()
    pierwszy = not baza.wez("poczta_ostatnio")
    try:
        with k as p:
            znane_id = {r["id"] for r in baza.wiele("SELECT id FROM maile")}
            domeny = {d for r in baza.wiele("SELECT DISTINCT nadawca FROM maile WHERE oferta_id IS NOT NULL") for d in [r["nadawca"].rsplit("@", 1)[-1]]
                      if not re.search(r"gmail|outlook|wp\.pl|o2\.pl|onet|interia|yahoo", d)}
            nowe = [n for n in p.naglowki(od_kiedy(cfg, baza.wez("poczta_ostatnio"))) if n.id not in znane_id and interesujacy(n.nadawca, n.temat, domeny)]
            pilne: list[str] = []
            for n in sorted(nowe, key=lambda x: x.czas):       # od najstarszego, żeby statusy szły po kolei
                try:
                    m = p.tresc(n)
                except BladPoczty as e:
                    log.warning("%s: %s", n.temat, e)
                    continue
                wynik["maile"] += 1
                tekst = przetworz(baza, m, wynik)
                if tekst:
                    pilne.append(tekst)
        baza.ustaw("poczta_ostatnio", start)
        polacz_powtorki(baza)      # oferta z listy, na którą aplikowałeś na innym portalu
        if pilne and not pierwszy:
            for t in pilne:
                powiadom(cfg, t)
        elif pilne:
            powiadom(cfg, "Wczytałem Twoje aplikacje z poczty. Wymagają działania:\n" + "\n".join(pilne[-8:]))
    except BladPoczty as e:
        wynik["blad"] = str(e)
        log.warning("Poczta: %s", e)
    except Exception as e:
        wynik["blad"] = f"Nie udało się sprawdzić poczty ({type(e).__name__})"
        log.exception("Poczta")
    finally:
        baza.koniec_przebiegu(pid, wynik)
        _TRWA.release()
    return wynik


def przetworz(baza: Baza, m: Mail, wynik: dict[str, Any]) -> str:
    """Obsługuje jeden mail. Zwraca tekst powiadomienia, jeśli trzeba działać."""
    r = rozpoznaj(m)
    if r.klasa == "alert":
        with baza.tx() as c:
            for u, t in r.linki:
                wynik["linki"] += c.execute("INSERT OR IGNORE INTO alerty(url, tytul, firma, czas) VALUES(?,?,?,?)", (adres_pracuj(u) or kanoniczny(u), t, _firma_alertu(m.nadawca), m.czas)).rowcount
        _zapisz(baza, m, r, "pominiety")
        return ""
    if r.klasa in ("podsumowanie", "konto", "inne"):
        _zapisz(baza, m, r, "pominiety")
        return ""

    oid, pewne = dopasuj(baza, r, f"{m.temat} {tekst_maila(m)}")
    if r.poza_portalem and pewne and (baza.oferta(oid) or {}).get("status") not in WYSLANE:
        _zapisz(baza, m, r, "przypisany", oid)      # ten mail przychodzi już po wejściu na stronę firmy, formularz może być jeszcze pusty
        return ""
    if r.klasa == "niejasny":
        _zapisz(baza, m, r, "do_sprawdzenia", oid if pewne else None)
        wynik["do_sprawdzenia"] += 1
        return ""
    if oid is None and (r.portal_id or (r.firma and r.stanowisko)):
        oid, pewne = _dodaj_z_maila(baza, m, r), True
        wynik["dodane"] += 1
    if oid is None or not pewne:
        _zapisz(baza, m, r, "do_sprawdzenia")
        wynik["do_sprawdzenia"] += 1
        return ""
    zmiana = ustaw_status(baza, oid, r.status, m)
    wynik["zmiany"] += zmiana
    _zapisz(baza, m, r, "przypisany", oid)
    if zmiana and r.status == "wymaga_dzialania":
        o = baza.oferta(oid) or {}
        return f"Wymaga działania: {o.get('tytul')} ({o.get('firma')}). Mail: „{m.temat}”\n{m.url}"
    return ""


def ustaw_status(baza: Baza, oid: int, na: str, m: Mail) -> bool:
    o = baza.oferta(oid)
    if not o:
        return False
    stary = o["status"]
    if stary in RANGA and na != "wymaga_dzialania" and RANGA[na] <= RANGA[stary]:
        return False
    if stary == na:
        return False
    if o["wysylka"]:
        return False        # aplikacja właśnie się wysyła, mail poczeka do następnego sprawdzenia
    baza.status(oid, na, f"Mail: {skroc(m.temat, 140)}", czas=m.czas, mail_id=m.id, mail_url=m.url, powod=None if stary in WYSLANE else "")
    return True


def _firma_alertu(nadawca: str) -> str:
    return "PKO Bank Polski" if "0007177254" in nadawca else "JTI" if "jti" in nadawca else "PMI" if "pmi" in nadawca else ""


def _zapisz(baza: Baza, m: Mail, r: Rozpoznanie, stan: str, oid: int | None = None) -> None:
    # Z maili niezwiązanych z rekrutacją zostaje tylko identyfikator
    obcy = r.klasa == "inne"
    with baza.tx() as c:
        c.execute("INSERT OR REPLACE INTO maile(id, czas, nadawca, temat, fragment, klasa, stan, oferta_id, firma, stanowisko, url) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (m.id, m.czas, "" if obcy else m.nadawca, "" if obcy else m.temat, "" if obcy else skroc(tekst_maila(m).replace("\n", " "), 320),
                   r.status or r.klasa, stan, oid, r.firma, r.stanowisko, m.url))


def _dodaj_z_maila(baza: Baza, m: Mail, r: Rozpoznanie) -> int:
    """Aplikacja wysłana poza tą aplikacją: tworzy pozycję, żeby nie proponować jej drugi raz."""
    if r.portal_id:
        url, zr = adres_pracuj(f"https://www.pracuj.pl/praca/oferta,{r.portal_id}"), "pracuj"
    else:
        f, s = klucz_firmy(r.firma).replace(" ", "-") or "firma", klucz_stanowiska(r.stanowisko).replace(" ", "-") or "aplikacja"
        url, zr = f"https://poczta.lokalnie/{f}/{s}", "poczta"
    o = Oferta(url=url, tytul=r.stanowisko or "Aplikacja", firma=r.firma, lokalizacja="Warszawa" if zr == "pracuj" else "", zrodlo=zr, portal_id=r.portal_id, ma_szczegoly=True)
    return baza.dodaj(o, "wyslana", czas=m.czas, opis="Aplikacja odczytana z poczty", mail_url=m.url, odcisk=odcisk(r.firma, r.stanowisko, "Warszawa"))


def podobienstwo(a: str, b: str) -> float:
    a, b = klucz_stanowiska(a), klucz_stanowiska(b)
    if not a or not b:
        return 0.0
    sa, sb = set(a.split()), set(b.split())
    return max(SequenceMatcher(None, a, b).ratio(), len(sa & sb) / max(1, min(len(sa), len(sb))) * (0.95 if min(len(sa), len(sb)) >= 2 else 0.7))


_OGOLNE = re.compile(r"(staz|praktyk|intern|trainee|junior|mlodsz|specjalist|asystent|program$|dzial|department|warsz)")


def _skrot_firmy(klucz: str) -> str:
    """„kowalski & gamma” -> „kg”. Firmy podpisują maile skrótem, a w ogłoszeniu mają pełną nazwę."""
    s = [x for x in klucz.split(" ") if x[:1].isalnum()]
    return "".join(x[0] for x in s) if len(s) > 1 else ""


def dopasuj(baza: Baza, r: Rozpoznanie, tresc: str = "") -> tuple[int | None, bool]:
    """Zwraca (id oferty, czy na pewno). Numer z Pracuj.pl jest pewny, reszta idzie po firmie i stanowisku."""
    if r.portal_id:
        o = baza.jeden("SELECT id FROM oferty WHERE zrodlo='pracuj' AND portal_id=?", r.portal_id) or baza.znajdz_url(f"https://www.pracuj.pl/praca/oferta,{r.portal_id}")
        if o:
            return o["id"], True
    kf = klucz_firmy(r.firma)
    mozliwe = (*WYSLANE, "do_recznego", "blad")        # także te, które właśnie kończysz sam albo nie pokazały potwierdzenia
    znaki = ",".join("?" * len(mozliwe))
    kand, cale_nazwy, slowa = [], [], f" {klucz_stanowiska(tresc[:4000])} "
    for o in baza.wiele(f"SELECT id, tytul, firma FROM oferty WHERE status IN ({znaki}) ORDER BY id DESC", *mozliwe):
        k, s = klucz_firmy(o["firma"]), klucz_stanowiska(o["tytul"])
        ta_firma = bool(k and kf) and (k == kf or k in kf.split(" ") or kf in k.split(" ") or (len(k) > 4 and len(kf) > 4 and (k in kf or kf in k)) or _skrot_firmy(k) == re.sub(r"[^a-z0-9]", "", kf))
        if ta_firma:
            kand.append((podobienstwo(o["tytul"], r.stanowisko) if r.stanowisko else 0.0, o["id"]))
        wlasne = [x for x in s.split() if len(x) > 2 and not _OGOLNE.match(x)]      # „Stażysta w dziale IT” pasuje do pół rynku
        if len(wlasne) >= (1 if ta_firma else 4) and f" {s} " in slowa:
            cale_nazwy.append(o["id"])
    if len(cale_nazwy) == 1 and not r.portal_id:
        return cale_nazwy[0], True      # pełna nazwa stanowiska stoi w treści maila
    if not kand:
        return None, False
    kand.sort(reverse=True)
    naj = kand[0]
    if r.portal_id:
        # Ten sam pracodawca, inny numer: inna oferta na Pracuj.pl
        return (naj[1], True) if naj[0] >= 0.93 else (None, False)
    if naj[0] >= 0.72 and (len(kand) == 1 or naj[0] - kand[1][0] >= 0.1):
        return naj[1], True
    if not r.stanowisko and len(kand) == 1:
        return naj[1], True
    if r.stanowisko and naj[0] < 0.5:
        return None, False      # inne stanowisko w tej samej firmie
    return naj[1], False


def dopasuj_zalegle(baza: Baza) -> int:
    """Maile czekające w „Do sprawdzenia” przechodzą przez nowe zasady dopasowania."""
    ile = 0
    for w in baza.wiele("SELECT * FROM maile WHERE stan='do_sprawdzenia' ORDER BY czas"):
        if w["klasa"] not in RANGA:
            continue
        r = Rozpoznanie("status", w["klasa"], w["firma"], w["stanowisko"])
        oid, pewne = dopasuj(baza, r, f"{w['temat']} {w['fragment']}")
        if oid and pewne:
            ustaw_status(baza, oid, r.status, Mail(w["id"], w["czas"], w["nadawca"], "", w["temat"], url=w["url"]))
            with baza.tx() as c:
                c.execute("UPDATE maile SET stan='przypisany', oferta_id=? WHERE id=?", (oid, w["id"]))
            ile += 1
    return ile


def przypisz(baza: Baza, mail_id: str, oid: int | None, status: str) -> None:
    """Twoja decyzja w sekcji „Do sprawdzenia”."""
    m = baza.jeden("SELECT * FROM maile WHERE id=?", mail_id)
    if not m:
        raise ValueError("Nie ma takiego maila")
    if oid is not None:
        if status not in STATUSY:
            raise ValueError("Nieznany status")
        baza.status(oid, status, f"Mail przypisany ręcznie: {skroc(m['temat'], 120)}", czas=m["czas"], mail_id=mail_id, mail_url=m["url"])
    with baza.tx() as c:
        c.execute("UPDATE maile SET stan=?, oferta_id=? WHERE id=?", ("przypisany" if oid is not None else "pominiety", oid, mail_id))


