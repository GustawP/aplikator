"""Baza SQLite: oferty, historia statusów, paczki do wysłania, zgody na wysyłkę i maile."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

from .oferta import Oferta, kanoniczny, klucz_stanowiska, prawie_ten_sam_tytul, ta_sama_firma, to_samo_ogloszenie, wspolna_tresc

STATUSY: dict[str, str] = {
    "czeka_na_decyzje": "Do decyzji", "do_recznego": "Do ręcznego wysłania", "wyslana": "Wysłana", "dostarczona": "Dostarczona",
    "obejrzana": "Obejrzana", "wymaga_dzialania": "Wymaga działania", "nabor_zamkniety": "Nabór zamknięty", "odmowa": "Odmowa",
    "blad": "Błąd", "nie_wysylaj": "Nie wysyłam", "odfiltrowana": "Odfiltrowane",
}
WYSLANE = ("wyslana", "dostarczona", "obejrzana", "wymaga_dzialania", "nabor_zamkniety", "odmowa")
MOZNA_WYSLAC = ("czeka_na_decyzje", "do_recznego", "blad")

SCHEMAT = """
CREATE TABLE IF NOT EXISTS oferty (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    adres TEXT NOT NULL,
    odcisk TEXT NOT NULL,
    zrodlo TEXT NOT NULL,
    portal_id TEXT DEFAULT '',
    tytul TEXT NOT NULL,
    firma TEXT DEFAULT '',
    lokalizacja TEXT DEFAULT '',
    tryb TEXT DEFAULT '',
    umowa TEXT DEFAULT '[]',
    poziom TEXT DEFAULT '[]',
    wymiar TEXT DEFAULT '[]',
    stawka TEXT DEFAULT '',
    jezyk TEXT DEFAULT '',
    opublikowano TEXT DEFAULT '',
    wygasa TEXT DEFAULT '',
    sekcje TEXT DEFAULT '{}',
    fakty TEXT DEFAULT '{}',
    technologie TEXT DEFAULT '[]',
    tresc TEXT DEFAULT '',
    aplikuj TEXT DEFAULT '{}',
    kategoria TEXT DEFAULT '',
    priorytet INTEGER DEFAULT 0,
    punkty INTEGER DEFAULT 0,
    za TEXT DEFAULT '[]',
    ryzyka TEXT DEFAULT '[]',
    status TEXT NOT NULL,
    powod TEXT DEFAULT '',
    wysylka TEXT DEFAULT '',
    pdf_wyslany TEXT DEFAULT '',
    mail_url TEXT DEFAULT '',
    znaleziono TEXT NOT NULL,
    widziana TEXT NOT NULL,
    zmiana_statusu TEXT NOT NULL,
    obejrzane_przeze_mnie INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS i_oferty_odcisk ON oferty(odcisk);
CREATE INDEX IF NOT EXISTS i_oferty_status ON oferty(status);
CREATE TABLE IF NOT EXISTS linki (url TEXT PRIMARY KEY, oferta_id INTEGER NOT NULL REFERENCES oferty(id) ON DELETE CASCADE, zrodlo TEXT, adres TEXT);
CREATE TABLE IF NOT EXISTS historia (
    id INTEGER PRIMARY KEY, oferta_id INTEGER NOT NULL REFERENCES oferty(id) ON DELETE CASCADE,
    czas TEXT NOT NULL, z TEXT, na TEXT NOT NULL, opis TEXT DEFAULT '', mail_id TEXT DEFAULT '', mail_url TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS paczki (
    oferta_id INTEGER PRIMARY KEY REFERENCES oferty(id) ON DELETE CASCADE,
    wersja TEXT NOT NULL, jezyk TEXT NOT NULL, cv TEXT NOT NULL, temat TEXT DEFAULT '', wiadomosc TEXT DEFAULT '',
    odpowiedzi TEXT DEFAULT '[]', braki TEXT DEFAULT '[]', pdf TEXT DEFAULT '', autor TEXT DEFAULT 'reguly', utworzono TEXT NOT NULL,
    autorzy TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS zgody (
    token TEXT PRIMARY KEY, oferta_id INTEGER NOT NULL, wersja TEXT NOT NULL, utworzono TEXT NOT NULL, uzyto TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pytania (
    id INTEGER PRIMARY KEY, oferta_id INTEGER NOT NULL REFERENCES oferty(id) ON DELETE CASCADE, klucz TEXT NOT NULL,
    tresc TEXT NOT NULL, typ TEXT DEFAULT 'tekst', opcje TEXT DEFAULT '[]', wymagane INTEGER DEFAULT 1, odpowiedz TEXT DEFAULT '',
    UNIQUE(oferta_id, klucz)
);
CREATE TABLE IF NOT EXISTS pamiec (klucz TEXT PRIMARY KEY, tresc TEXT, odpowiedz TEXT NOT NULL, czas TEXT);
CREATE TABLE IF NOT EXISTS umiejetnosci (nazwa TEXT PRIMARY KEY, stan TEXT NOT NULL, czas TEXT);
CREATE TABLE IF NOT EXISTS maile (
    id TEXT PRIMARY KEY, czas TEXT, nadawca TEXT, temat TEXT, fragment TEXT, klasa TEXT, stan TEXT NOT NULL,
    oferta_id INTEGER, firma TEXT DEFAULT '', stanowisko TEXT DEFAULT '', url TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS alerty (url TEXT PRIMARY KEY, tytul TEXT, firma TEXT, czas TEXT, wczytany INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS przebiegi (id INTEGER PRIMARY KEY, rodzaj TEXT, start TEXT, koniec TEXT, wynik TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS ustawienia (klucz TEXT PRIMARY KEY, wartosc TEXT);
"""

# Kolumny dodane po wersji 1.0: starsza baza dostaje je przy pierwszym uruchomieniu nowej wersji
_NOWE_KOLUMNY = {"oferty": {"klucz_tytulu": "TEXT DEFAULT ''", "kategoria_portalu": "TEXT DEFAULT ''"}, "paczki": {"autorzy": "TEXT DEFAULT '{}'"}}

_JSON = {"umowa", "poziom", "wymiar", "sekcje", "fakty", "technologie", "aplikuj", "za", "ryzyka", "cv", "odpowiedzi", "braki", "opcje", "wynik", "autorzy"}


def teraz() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _wiersz(r: sqlite3.Row | None) -> dict[str, Any] | None:
    if r is None:
        return None
    d = dict(r)
    for k in _JSON & d.keys():
        if isinstance(d[k], str):
            d[k] = json.loads(d[k] or "null")
    return d


class ZlaZmiana(Exception):
    """Operacja niedozwolona w obecnym stanie oferty."""


class Baza:
    """Jedno połączenie na wątek, zapis w krótkich transakcjach."""

    def __init__(self, sciezka: Path | str):
        self.sciezka = str(sciezka)
        self._lokalne = threading.local()
        with self.tx() as c:
            c.executescript(SCHEMAT)
        self._uzupelnij_kolumny()

    def _uzupelnij_kolumny(self) -> None:
        with self.tx() as c:
            for tabela, kolumny in _NOWE_KOLUMNY.items():
                sa = {r["name"] for r in c.execute(f"PRAGMA table_info({tabela})")}
                for nazwa, typ in kolumny.items():
                    if nazwa not in sa:
                        c.execute(f"ALTER TABLE {tabela} ADD COLUMN {nazwa} {typ}")
            c.execute("CREATE INDEX IF NOT EXISTS i_oferty_tytul ON oferty(klucz_tytulu)")
            for r in c.execute("SELECT id, tytul FROM oferty WHERE klucz_tytulu=''").fetchall():
                c.execute("UPDATE oferty SET klucz_tytulu=? WHERE id=?", (klucz_stanowiska(r["tytul"]) or "-", r["id"]))

    @property
    def pol(self) -> sqlite3.Connection:
        c = getattr(self._lokalne, "c", None)
        if c is None:
            c = sqlite3.connect(self.sciezka, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=30000")
            self._lokalne.c = c
        return c

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.pol
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            if c.in_transaction:
                c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise

    def jeden(self, sql: str, *p: Any) -> dict[str, Any] | None:
        return _wiersz(self.pol.execute(sql, p).fetchone())

    def wiele(self, sql: str, *p: Any) -> list[dict[str, Any]]:
        return [_wiersz(r) for r in self.pol.execute(sql, p).fetchall()]  # type: ignore[misc]

    # --- oferty ---
    def znajdz_url(self, url: str) -> dict[str, Any] | None:
        k = kanoniczny(url)
        return self.jeden("SELECT * FROM oferty WHERE url=?", k) or \
            self.jeden("SELECT o.* FROM oferty o JOIN linki l ON l.oferta_id=o.id WHERE l.url=?", k)

    def znajdz_odcisk(self, odcisk: str) -> dict[str, Any] | None:
        return self.jeden("SELECT * FROM oferty WHERE odcisk=? ORDER BY CASE status WHEN 'odfiltrowana' THEN 1 ELSE 0 END, id DESC LIMIT 1", odcisk)

    def znajdz_to_samo(self, o: Oferta) -> dict[str, Any] | None:
        """To samo ogłoszenie z innego portalu, także gdy podaje on inną nazwę firmy."""
        klucz = klucz_stanowiska(o.tytul)
        if not klucz:
            return None
        for r in self.wiele("SELECT * FROM oferty WHERE klucz_tytulu=? ORDER BY CASE status WHEN 'odfiltrowana' THEN 1 ELSE 0 END, id DESC", klucz):
            if to_samo_ogloszenie(r["firma"], r["tresc"], o.firma, o.tresc):
                return r
        if len(o.tresc) > 200:
            # Dwa podobne ogłoszenia na jednym portalu to zwykle dwa różne nabory, dlatego porównujemy tylko różne portale
            for r in self.wiele("SELECT id, tytul, firma FROM oferty WHERE status<>'odfiltrowana' AND tresc<>'' AND zrodlo<>? ORDER BY id DESC", o.zrodlo):
                if prawie_ten_sam_tytul(r["tytul"], o.tytul) and ta_sama_firma(r["firma"], o.firma):
                    cala = self.oferta(r["id"])
                    if cala and (wspolna_tresc(cala["tresc"], o.tresc) or 0) >= 0.7:
                        return cala
        return None

    def oferta(self, oid: int) -> dict[str, Any] | None:
        return self.jeden("SELECT * FROM oferty WHERE id=?", oid)

    def widziana(self, oid: int) -> None:
        with self.tx() as c:
            c.execute("UPDATE oferty SET widziana=? WHERE id=?", (teraz(), oid))

    def dodaj_link(self, oid: int, url: str, zrodlo: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO linki(url, oferta_id, zrodlo, adres) VALUES(?,?,?,?)", (kanoniczny(url), oid, zrodlo, url))

    def dodaj(self, o: Oferta, status: str, *, powod: str = "", wynik: Any = None, opis: str = "", czas: str | None = None,
              mail_url: str = "", odcisk: str | None = None) -> int:
        """Zapisuje nową ofertę. Adres jest unikalny, drugi zapis tego samego ogłoszenia rzuca wyjątek."""
        t = czas or teraz()
        j = lambda x: json.dumps(x, ensure_ascii=False)
        with self.tx() as c:
            cur = c.execute(
                """INSERT INTO oferty(url, adres, odcisk, zrodlo, portal_id, tytul, firma, lokalizacja, tryb, umowa, poziom, wymiar, stawka, jezyk,
                   opublikowano, wygasa, sekcje, fakty, technologie, tresc, aplikuj, kategoria, priorytet, punkty, za, ryzyka, status, powod,
                   mail_url, znaleziono, widziana, zmiana_statusu, klucz_tytulu, kategoria_portalu)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (kanoniczny(o.url), o.url, odcisk or o.odcisk, o.zrodlo, o.portal_id, o.tytul or "(bez tytułu)", o.firma, o.lokalizacja, o.tryb, j(o.umowa),
                 j(o.poziom), j(o.wymiar), o.stawka, o.jezyk, o.opublikowano, o.wygasa, j(o.sekcje), j(o.fakty), j(o.technologie), o.tresc,
                 j(o.aplikuj), getattr(wynik, "kategoria", ""), getattr(wynik, "priorytet", 0), getattr(wynik, "punkty", 0),
                 j(getattr(wynik, "za", [])), j(getattr(wynik, "ryzyka", [])), status, powod, mail_url, t, t, t,
                 klucz_stanowiska(o.tytul) or "-", o.kategoria_portalu))
            oid = int(cur.lastrowid or 0)
            c.execute("INSERT INTO historia(oferta_id, czas, z, na, opis, mail_url) VALUES(?,?,?,?,?,?)", (oid, t, "", status, opis or powod, mail_url))
            return oid

    def zapisz_pola(self, oid: int, **pola: Any) -> None:
        dozwolone = {"sekcje", "fakty", "punkty", "ryzyka", "za", "aplikuj", "stawka", "umowa", "tytul", "firma", "lokalizacja", "powod",
                     "kategoria", "priorytet", "pdf_wyslany", "obejrzane_przeze_mnie", "tresc", "technologie", "jezyk", "odcisk", "portal_id"}
        zle = set(pola) - dozwolone
        if zle:
            raise ValueError(f"Niedozwolone pola: {zle}")
        kol = ", ".join(f"{k}=?" for k in pola)
        wart = [json.dumps(v, ensure_ascii=False) if k in _JSON else v for k, v in pola.items()]
        with self.tx() as c:
            c.execute(f"UPDATE oferty SET {kol} WHERE id=?", (*wart, oid))
            if "tytul" in pola:
                c.execute("UPDATE oferty SET klucz_tytulu=? WHERE id=?", (klucz_stanowiska(pola["tytul"]) or "-", oid))

    def status(self, oid: int, na: str, opis: str = "", *, czas: str | None = None, mail_id: str = "", mail_url: str = "", powod: str | None = None) -> None:
        """Zmienia status i dopisuje historię."""
        if na not in STATUSY:
            raise ValueError(f"Nieznany status {na}")
        t = czas or teraz()
        with self.tx() as c:
            r = c.execute("SELECT status FROM oferty WHERE id=?", (oid,)).fetchone()
            if not r:
                raise ZlaZmiana("Nie ma takiej oferty")
            c.execute("UPDATE oferty SET status=?, zmiana_statusu=?, powod=COALESCE(?, powod), mail_url=CASE WHEN ?<>'' THEN ? ELSE mail_url END WHERE id=?",
                      (na, t, powod, mail_url, mail_url, oid))
            c.execute("INSERT INTO historia(oferta_id, czas, z, na, opis, mail_id, mail_url) VALUES(?,?,?,?,?,?,?)",
                      (oid, t, r["status"], na, opis, mail_id, mail_url))

    def historia(self, oid: int) -> list[dict[str, Any]]:
        return self.wiele("SELECT * FROM historia WHERE oferta_id=? ORDER BY czas, id", oid)

    def liczniki(self) -> dict[str, int]:
        d = {k: 0 for k in STATUSY}
        for r in self.pol.execute("SELECT status, COUNT(*) n FROM oferty GROUP BY status"):
            d[r["status"]] = r["n"]
        return d

    # --- paczki (CV, wiadomość, odpowiedzi) ---
    def paczka(self, oid: int) -> dict[str, Any] | None:
        return self.jeden("SELECT * FROM paczki WHERE oferta_id=?", oid)

    def zapisz_paczke(self, oid: int, p: dict[str, Any]) -> None:
        j = lambda x: json.dumps(x, ensure_ascii=False)
        with self.tx() as c:
            r = c.execute("SELECT wysylka FROM oferty WHERE id=?", (oid,)).fetchone()
            if r and r["wysylka"]:
                raise ZlaZmiana("Trwa wysyłanie tej aplikacji, treści nie można teraz zmienić")
            c.execute("""INSERT INTO paczki(oferta_id, wersja, jezyk, cv, temat, wiadomosc, odpowiedzi, braki, pdf, autor, utworzono, autorzy)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(oferta_id) DO UPDATE SET wersja=excluded.wersja, jezyk=excluded.jezyk,
                         cv=excluded.cv, temat=excluded.temat, wiadomosc=excluded.wiadomosc, odpowiedzi=excluded.odpowiedzi, braki=excluded.braki,
                         pdf=excluded.pdf, autor=excluded.autor, utworzono=excluded.utworzono, autorzy=excluded.autorzy""",
                      (oid, p["wersja"], p["jezyk"], j(p["cv"]), p["temat"], p["wiadomosc"], j(p["odpowiedzi"]), j(p["braki"]), p["pdf"], p["autor"], teraz(), j(p.get("autorzy") or {})))

    def podpisz_paczke(self, oid: int, wersja: str, autorzy: dict[str, Any]) -> None:
        """Dopisuje, kto napisał gotową paczkę. Treści i jej wersji to nie zmienia."""
        with self.tx() as c:
            c.execute("UPDATE paczki SET autorzy=? WHERE oferta_id=? AND wersja=?", (json.dumps(autorzy, ensure_ascii=False), oid, wersja))

    # --- zgoda na wysłanie: jedno kliknięcie = jedna wysyłka dokładnie tej wersji ---
    def zgoda(self, oid: int, wersja: str) -> str:
        """Tworzy jednorazową zgodę i blokuje ofertę. Rzuca ZlaZmiana, jeśli wysłać nie wolno."""
        with self.tx() as c:
            p = c.execute("SELECT wersja, pdf FROM paczki WHERE oferta_id=?", (oid,)).fetchone()
            if not p:
                raise ZlaZmiana("Najpierw przygotuj CV i wiadomość")
            if p["wersja"] != wersja:
                raise ZlaZmiana("Treść zmieniła się od czasu, gdy ją widziałeś. Sprawdź podgląd i kliknij jeszcze raz")
            brak = c.execute("SELECT COUNT(*) FROM pytania WHERE oferta_id=? AND wymagane=1 AND odpowiedz=''", (oid,)).fetchone()[0]
            if brak:
                raise ZlaZmiana("Odpowiedz najpierw na pytania z formularza")
            znaki = ",".join("?" * len(MOZNA_WYSLAC))
            zm = c.execute(f"UPDATE oferty SET wysylka='w_toku' WHERE id=? AND wysylka='' AND status IN ({znaki})", (oid, *MOZNA_WYSLAC))
            if zm.rowcount != 1:
                raise ZlaZmiana("Ta aplikacja jest już wysłana, odrzucona albo właśnie się wysyła")
            token = secrets.token_urlsafe(24)
            c.execute("INSERT INTO zgody(token, oferta_id, wersja, utworzono) VALUES(?,?,?,?)", (token, oid, wersja, teraz()))
            return token

    def zuzyj_zgode(self, token: str) -> dict[str, Any]:
        """Jedyna droga do wysłania. Zgoda działa raz i tylko dla wersji, którą widziałeś."""
        with self.tx() as c:
            z = c.execute("SELECT * FROM zgody WHERE token=?", (token,)).fetchone()
            if not z or z["uzyto"]:
                raise ZlaZmiana("Brak ważnej zgody na wysłanie")
            p = c.execute("SELECT wersja FROM paczki WHERE oferta_id=?", (z["oferta_id"],)).fetchone()
            if not p or p["wersja"] != z["wersja"]:
                raise ZlaZmiana("Treść zmieniła się po kliknięciu, wysyłka wstrzymana")
            c.execute("UPDATE zgody SET uzyto=? WHERE token=?", (teraz(), token))
            return dict(z)

    def koniec_wysylki(self, oid: int) -> None:
        with self.tx() as c:
            c.execute("UPDATE oferty SET wysylka='' WHERE id=?", (oid,))

    def po_restarcie(self) -> int:
        """Wysyłki przerwane zamknięciem aplikacji nie są wznawiane. Trafiają do statusu Błąd do sprawdzenia."""
        przerwane = self.wiele("SELECT id FROM oferty WHERE wysylka<>''")
        for r in przerwane:
            self.koniec_wysylki(r["id"])
            self.status(r["id"], "blad", "Aplikacja została zamknięta w trakcie wysyłania. Sprawdź na portalu, czy zgłoszenie doszło, zanim wyślesz je ponownie",
                        powod="Wysyłanie przerwane, sprawdź na portalu, czy zgłoszenie doszło")
        with self.tx() as c:
            c.execute("UPDATE zgody SET uzyto='anulowana' WHERE uzyto=''")
        return len(przerwane)

    # --- pytania z formularzy ---
    def pytania(self, oid: int) -> list[dict[str, Any]]:
        return self.wiele("SELECT * FROM pytania WHERE oferta_id=? ORDER BY id", oid)

    def dodaj_pytania(self, oid: int, lista: Iterable[dict[str, Any]]) -> None:
        with self.tx() as c:
            for p in lista:
                zapam = c.execute("SELECT odpowiedz FROM pamiec WHERE klucz=?", (p["klucz"],)).fetchone()
                c.execute("""INSERT INTO pytania(oferta_id, klucz, tresc, typ, opcje, wymagane, odpowiedz) VALUES(?,?,?,?,?,?,?)
                             ON CONFLICT(oferta_id, klucz) DO UPDATE SET typ=excluded.typ, opcje=excluded.opcje, wymagane=excluded.wymagane""",
                          (oid, p["klucz"], p["tresc"], p.get("typ", "tekst"), json.dumps(p.get("opcje", []), ensure_ascii=False),
                           int(p.get("wymagane", True)), zapam["odpowiedz"] if zapam else p.get("odpowiedz", "")))

    def odpowiedz(self, oid: int, pid: int, tekst: str, zapamietaj: bool) -> None:
        with self.tx() as c:
            r = c.execute("SELECT klucz, tresc FROM pytania WHERE id=? AND oferta_id=?", (pid, oid)).fetchone()
            if not r:
                raise ZlaZmiana("Nie ma takiego pytania")
            c.execute("UPDATE pytania SET odpowiedz=? WHERE id=?", (tekst, pid))
            if zapamietaj and tekst:
                c.execute("INSERT INTO pamiec(klucz, tresc, odpowiedz, czas) VALUES(?,?,?,?) ON CONFLICT(klucz) DO UPDATE SET odpowiedz=excluded.odpowiedz, czas=excluded.czas",
                          (r["klucz"], r["tresc"], tekst, teraz()))

    # --- umiejętności, które potwierdzasz sam ---
    def umiejetnosci(self) -> dict[str, str]:
        return {r["nazwa"]: r["stan"] for r in self.wiele("SELECT * FROM umiejetnosci")}

    def ustaw_umiejetnosc(self, nazwa: str, stan: str) -> None:
        with self.tx() as c:
            if stan:
                c.execute("INSERT INTO umiejetnosci(nazwa, stan, czas) VALUES(?,?,?) ON CONFLICT(nazwa) DO UPDATE SET stan=excluded.stan", (nazwa, stan, teraz()))
            else:
                c.execute("DELETE FROM umiejetnosci WHERE nazwa=?", (nazwa,))

    # --- drobiazgi ---
    def ustaw(self, k: str, v: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO ustawienia(klucz, wartosc) VALUES(?,?) ON CONFLICT(klucz) DO UPDATE SET wartosc=excluded.wartosc", (k, v))

    def wez(self, k: str, domyslnie: str = "") -> str:
        r = self.pol.execute("SELECT wartosc FROM ustawienia WHERE klucz=?", (k,)).fetchone()
        return r["wartosc"] if r else domyslnie

    def przebieg(self, rodzaj: str) -> int:
        with self.tx() as c:
            return int(c.execute("INSERT INTO przebiegi(rodzaj, start) VALUES(?,?)", (rodzaj, teraz())).lastrowid or 0)

    def koniec_przebiegu(self, pid: int, wynik: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute("UPDATE przebiegi SET koniec=?, wynik=? WHERE id=?", (teraz(), json.dumps(wynik, ensure_ascii=False), pid))
