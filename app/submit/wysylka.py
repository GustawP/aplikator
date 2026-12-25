"""Jedyne miejsce, z którego wychodzi aplikacja. Wymaga jednorazowej zgody utworzonej kliknięciem „Wyślij”."""
from __future__ import annotations

import logging
import re
import shutil
import smtplib
import threading
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from ..config import Config
from ..db import Baza
from ..paczka import master, sprawdz_pdf
from ..powiadomienia import powiadom
from ..text import skroc
from . import przekazanie
from .formularz import OTWARTE_OKNO, WynikWysylki, stan_okna, wyslij_formularzem
from .pola import Kontekst

log = logging.getLogger("aplikator.wysylka")

MA_ODPOWIEDZ = ("dostarczona", "obejrzana", "wymaga_dzialania", "nabor_zamkniety", "odmowa")      # firma lub portal potwierdziły aplikację mailem


def sposob(cfg: Config, o: dict[str, Any]) -> dict[str, str]:
    """Co się stanie po kliknięciu „Wyślij”. Pokazywane pod przyciskiem."""
    a = o.get("aplikuj") or {}
    r, adres = a.get("rodzaj", "strona"), a.get("adres") or o.get("adres", "")
    if r == "email":
        if cfg.smtp_gotowy:
            return {"tryb": "auto", "opis": f"E-mail z CV na adres {adres}", "adres": adres}
        return {"tryb": "reczny", "opis": f"Zgłoszenie idzie e-mailem na {adres}. Dodaj hasło aplikacji Gmail w .env, a wyślę je stąd", "adres": adres}
    if r == "erecruiter":
        return {"tryb": "auto", "opis": "Wypełnię i wyślę formularz eRecruiter", "adres": adres}
    if r == "linkedin":
        if cfg.get("zrodla.linkedin.easy_apply", False):
            return {"tryb": "auto", "opis": "Wypełnię i wyślę Easy Apply na LinkedInie", "adres": adres}
        return {"tryb": "przegladarka", "opis": "Otworzę ofertę na LinkedInie. Formularz Easy Apply wypełnisz i wyślesz sam", "adres": adres}
    # Portale wpuszczają do formularza ludzi, a nie okna sterowane programem, więc te formularze otwierają się w Twojej przeglądarce
    if r == "pracuj":
        return {"tryb": "przegladarka", "opis": "Otworzę formularz w Twojej przeglądarce, a pomocnik go wypełni. Ostatnie kliknięcie należy do Ciebie", "adres": adres}
    return {"tryb": "przegladarka", "opis": "Firma ma własny formularz: otworzę go w Twojej przeglądarce. Ikona pomocnika (Alt+A) wypełni, co się da, a wyślesz sam", "adres": adres}


def przeszkoda(cfg: Config, o: dict[str, Any]) -> str:
    """Co trzeba zrobić, zanim da się wysłać. Sprawdzane od razu po kliknięciu, zanim zgoda zostanie zużyta."""
    if cfg.przykladowe_dane and not cfg.dry_run:
        return "To dane przykładowej osoby. Wpisz swoje w config.yaml i master_cv.yaml, usuń w nich wiersz „przyklad: true” i uruchom aplikację ponownie"
    w_oknie_aplikacji = sposob(cfg, o)["tryb"] == "auto" and (o["aplikuj"] or {}).get("rodzaj") != "email"
    return OTWARTE_OKNO if w_oknie_aplikacji and not cfg.dry_run and stan_okna(cfg) == "otwarte" else ""


def wyslij(cfg: Config, baza: Baza, token: str) -> None:
    """Zużywa zgodę i wysyła dokładnie tę wersję, którą zatwierdziłeś. Nie ponawia niczego samo."""
    zgoda = baza.zuzyj_zgode(token)
    oid = zgoda["oferta_id"]
    try:
        o, p = baza.oferta(oid), baza.paczka(oid)
        assert o and p
        try:
            pdf = sprawdz_pdf(cfg, p)
        except ValueError as e:
            _zapisz(cfg, baza, o, None, WynikWysylki("blad", f"Nic nie zostało wysłane. {e}"))
            return
        s = sposob(cfg, o)
        if cfg.dry_run:
            _zapisz(cfg, baza, o, pdf, WynikWysylki("wyslana", f"SYMULACJA (tryb próbny), nic nie wyszło. Sposób: {s['opis']}"))
            return
        if s["tryb"] == "reczny":
            _zapisz(cfg, baza, o, pdf, WynikWysylki("reczne", s["opis"]))
        elif (o["aplikuj"] or {}).get("rodzaj") == "email":
            _zapisz(cfg, baza, o, pdf, _email(cfg, s["adres"], p, pdf))
        else:
            pyt = baza.pytania(oid)
            k = Kontekst(dane={a: str(b) for a, b in cfg.dane_osobowe.items()}, wiadomosc=p["wiadomosc"], master=master(cfg, baza), jezyk=p["jezyk"],
                         odpowiedzi={**{r["klucz"]: r["odpowiedz"] for r in baza.wiele("SELECT klucz, odpowiedz FROM pamiec")}, **{q["klucz"]: q["odpowiedz"] for q in pyt if q["odpowiedz"]}},
                         znane={q["klucz"] for q in pyt}, pracuj=(o["aplikuj"] or {}).get("rodzaj") == "pracuj", konto=cfg.env("GMAIL_ADRES"))
            if s["tryb"] == "przegladarka":
                _przekaz(cfg, baza, o, s["adres"], pdf, k, "Formularz otwarty w Twojej przeglądarce", "Dokończ formularz w swojej przeglądarce i kliknij w nim „Wyślij”")
                return

            def po_wyniku(w: WynikWysylki) -> None:
                if w.stan == "przegladarka":
                    _przekaz(cfg, baza, o, s["adres"], pdf, k, w.opis, w.opis)
                else:
                    _zapisz(cfg, baza, o, pdf, w)
            wyslij_formularzem(cfg, s["adres"], k, pdf, auto=True, przed_wyslaniem=lambda: None, po_wyniku=po_wyniku)
    except Exception as e:
        log.exception("Wysyłka oferty %s", oid)
        baza.status(oid, "blad", f"Nieoczekiwany błąd: {type(e).__name__}. Sprawdź, czy zgłoszenie nie wyszło, zanim wyślesz je ponownie", powod="Wysyłka przerwana błędem")
    finally:
        baza.koniec_wysylki(oid)


def _przekaz(cfg: Config, baza: Baza, o: dict[str, Any], adres: str, pdf: Path, k: Kontekst, opis: str, powod: str) -> None:
    """Resztę robisz w swojej przeglądarce. Do formularza pójdzie kopia PDF z tej chwili, więc późniejsze edycje jej nie zmienią."""
    kopia = zachowaj_pdf(cfg, o["id"], pdf)
    baza.zapisz_pola(o["id"], pdf_wyslany=kopia)
    przekazanie.dodaj(przekazanie.Zadanie(o["id"], adres, o["tytul"], o["firma"], cfg.dane_dir / kopia, k))
    baza.status(o["id"], "do_recznego", opis, powod=powod)
    baza.koniec_wysylki(o["id"])
    czekaj_na_maila(cfg, baza, o["id"])


# --- potwierdzenie z poczty ---
_CZEKAJA: dict[int, float] = {}
_CZEKAJA_BLOKADA = threading.Lock()


def czekaj_na_maila(cfg: Config, baza: Baza, oid: int, minuty: float = 40) -> None:
    """Portale potwierdzają aplikację mailem po kilku sekundach. Po Twoim kliknięciu sprawdza pocztę częściej niż zwykle, żeby status zmienił się sam."""
    from ..mail.klient import klient
    if klient(cfg) is None:
        return
    with _CZEKAJA_BLOKADA:
        pierwsza = not _CZEKAJA
        _CZEKAJA[oid] = time.monotonic() + minuty * 60
    if pierwsza:
        threading.Thread(target=_sprawdzaj_poczte, args=(cfg, baza), daemon=True).start()


def _sprawdzaj_poczte(cfg: Config, baza: Baza) -> None:
    from ..mail import monitor
    przerwa = 15.0
    while True:
        time.sleep(przerwa)
        przerwa = min(60.0, przerwa + 8)
        w = monitor.sprawdz(cfg, baza)
        with _CZEKAJA_BLOKADA:
            for oid, do in list(_CZEKAJA.items()):
                o = baza.oferta(oid)
                if not o or time.monotonic() > do or o["status"] in MA_ODPOWIEDZ or w.get("brak_dostepu"):
                    del _CZEKAJA[oid]
                    if o and o["status"] in MA_ODPOWIEDZ:
                        przekazanie.usun(oid)
            if not _CZEKAJA:
                return


def _zapisz(cfg: Config, baza: Baza, o: dict[str, Any], pdf: Path | None, w: WynikWysylki) -> None:
    oid, nazwa = o["id"], f"{o['tytul']}, {o['firma']}"
    if w.stan in ("wyslana", "niepewna") and pdf:
        baza.zapisz_pola(oid, pdf_wyslany=zachowaj_pdf(cfg, oid, pdf))
    if w.stan == "wyslana":
        baza.status(oid, "wyslana", w.opis, powod="")
    elif w.stan == "pytania":
        baza.dodaj_pytania(oid, w.pytania)
        baza.status(oid, "czeka_na_decyzje", f"{w.opis}: {skroc('; '.join(p['tresc'] for p in w.pytania), 300)}. Nic nie zostało wysłane", powod=w.opis)
        powiadom(cfg, f"Formularz ma pytania do Ciebie: {nazwa}. Odpowiedz w aplikacji i kliknij „Wyślij” jeszcze raz.")
    elif w.stan == "przerwane":
        baza.status(oid, "czeka_na_decyzje", w.opis, powod=w.opis)
    elif w.stan == "reczne":
        baza.status(oid, "do_recznego", w.opis, powod=w.opis)
        powiadom(cfg, f"Do ręcznego wysłania: {nazwa}. {w.opis}")
    else:
        baza.status(oid, "blad", w.opis, powod=w.opis)
        powiadom(cfg, f"Problem z wysłaniem: {nazwa}. {w.opis}")
    baza.koniec_wysylki(oid)
    if w.stan == "niepewna":
        czekaj_na_maila(cfg, baza, oid, 10)


def zachowaj_pdf(cfg: Config, oid: int, pdf: Path) -> str:
    """Kopia dokładnie tego pliku, który poszedł do firmy. Późniejsze edycje jej nie zmieniają."""
    kat = cfg.dane_dir / "wyslane" / f"{datetime.now():%Y-%m-%d}_{oid}"
    kat.mkdir(parents=True, exist_ok=True)
    cel = kat / pdf.name
    shutil.copy2(pdf, cel)
    return str(cel.relative_to(cfg.dane_dir))


def _email(cfg: Config, adres: str, p: dict[str, Any], pdf: Path) -> WynikWysylki:
    if not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", adres):
        return WynikWysylki("blad", "Nic nie zostało wysłane: adres e-mail z ogłoszenia jest nieprawidłowy")
    d = cfg.dane_osobowe
    w = EmailMessage()
    w["From"] = f"{d.get('imie', '')} {d.get('nazwisko', '')} <{cfg.env('GMAIL_ADRES')}>"
    w["To"] = adres
    w["Reply-To"] = cfg.get("wysylka.odpowiedz_na") or cfg.env("GMAIL_ADRES")
    w["Subject"] = p["temat"]
    w.set_content(p["wiadomosc"])
    w.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf", filename=pdf.name)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
            try:
                s.login(cfg.env("GMAIL_ADRES"), cfg.haslo_poczty)
            except smtplib.SMTPException:
                return WynikWysylki("blad", "Nic nie zostało wysłane: Gmail odrzucił logowanie. Sprawdź GMAIL_HASLO_APLIKACJI w .env")
            try:
                s.send_message(w)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as e:
                return WynikWysylki("blad", f"Nic nie zostało wysłane: serwer odrzucił wiadomość ({type(e).__name__})")
            except (smtplib.SMTPException, OSError):
                return WynikWysylki("niepewna", "Połączenie zerwało się w trakcie wysyłania. Sprawdź folder „Wysłane” w Gmailu, zanim wyślesz ponownie")
    except OSError:
        return WynikWysylki("blad", "Nic nie zostało wysłane: brak połączenia z serwerem poczty")
    return WynikWysylki("wyslana", f"E-mail z CV wysłany na {adres}")
