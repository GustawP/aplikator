"""Lokalny interfejs w przeglądarce. Dostępny tylko z tego komputera."""
from __future__ import annotations

import logging
import re
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field

from .. import __version__
from .. import cv as cvmod
from .. import autorzy, autostart, paczka, pipeline, porzadki
from .. import wiadomosc as wmod
from ..config import KATALOG, Config
from ..db import STATUSY, WYSLANE, Baza, ZlaZmiana
from ..filtry import KATEGORIE, koniec_studiow
from ..harmonogram import Harmonogram
from ..llm import LLM
from ..mail import monitor
from ..mail.klient import BladPoczty, GmailAuth, klient
from ..powiadomienia import kanaly_telefonu
from ..sources import wszystkie
from ..submit import formularz, przekazanie, wysylka

log = logging.getLogger("aplikator.web")
_TU = Path(__file__).resolve().parent
_szablony = Environment(loader=FileSystemLoader(_TU / "templates"), autoescape=select_autoescape(["html"]))


class Wyslij(BaseModel):
    wersja: str = Field(min_length=8, max_length=64)


class Zmiany(BaseModel):
    zmiany: dict[str, str] = Field(max_length=80)


class Odpowiedz(BaseModel):
    odpowiedz: str = Field(max_length=4000)
    zapamietaj: bool = False


class Umiejetnosc(BaseModel):
    nazwa: str = Field(min_length=1, max_length=60)
    stan: str = Field(pattern="^(znam|ucze_sie|)$")
    oferta_id: int | None = None


class Autostart(BaseModel):
    wlacz: bool


class Przypisanie(BaseModel):
    oferta_id: int | None = None
    status: str = ""


class Pomocnik(BaseModel):
    adres: str = ""
    oid: int | None = None
    reczna: bool = False
    wersja: str = ""
    pola: list[dict[str, Any]] = Field(default=[], max_length=600)
    przyciski: list[dict[str, Any]] = Field(default=[], max_length=600)
    konto: str = ""
    cv: str = Field(default="", max_length=20)
    dowod: str = Field(default="", max_length=400)


class Adres(BaseModel):
    adres: str = Field(pattern=r"^https?://", max_length=1500)


def _wersja_w_folderze() -> str:
    """Pliki mogły się zmienić, gdy program działa: wtedy strona prosi o ponowne uruchomienie."""
    try:
        x = re.search(r'__version__ = "([\d.]+)"', (KATALOG / "app" / "__init__.py").read_text(encoding="utf-8"))
        return x.group(1) if x else __version__
    except OSError:
        return __version__


def utworz(cfg: Config, baza: Baza, z_harmonogramem: bool = True) -> FastAPI:
    token = secrets.token_urlsafe(32)
    port = cfg.port
    stan: dict[str, Any] = {"harmonogram": None, "oauth": None}
    dozwolone = {f"127.0.0.1:{port}", f"localhost:{port}"}
    dodatek = przekazanie.pochodzenie()
    nazwy_zrodel = {k: v.nazwa for k, v in wszystkie().items()} | {"poczta": "Poczta"}

    @asynccontextmanager
    async def zycie(_: FastAPI):
        n = baza.po_restarcie()
        if n:
            log.warning("Przerwane wysyłki przeniesione do statusu Błąd: %s", n)
        w_tle(formularz.dopilnuj_starego_okna, cfg)
        w_tle(LLM(cfg).sprawdz)
        w_tle(pipeline.oczysc_cv, cfg, baza)
        if z_harmonogramem and not (cfg.dry_run and cfg.przykladowe_dane):          # pokaz z wymyślonymi ofertami sam niczego nie szuka
            # Najpierw poczta: oferty, na które już aplikowałeś, nie wracają wtedy na listę
            stan["harmonogram"] = Harmonogram(cfg, baza, {
                "poczta": (lambda: klient(cfg) is not None, lambda: monitor.sprawdz(cfg, baza)),
                "szukanie": (lambda: not pipeline.POSTEP["trwa"], lambda: pipeline.szukaj(cfg, baza))})
            stan["harmonogram"].start()
        yield
        if stan["harmonogram"]:
            stan["harmonogram"].stop()

    app = FastAPI(title="Aplikator", docs_url=None, redoc_url=None, openapi_url=None, lifespan=zycie)
    app.state.token = token

    @app.middleware("http")
    async def ochrona(r: Request, dalej):
        """Tylko ten komputer i tylko ta strona: chroni przed innymi witrynami otwartymi w przeglądarce."""
        if r.headers.get("host", "") not in dozwolone:
            return JSONResponse({"blad": "Aplikacja działa tylko pod adresem lokalnym"}, status_code=403)
        if r.url.path.startswith("/api/pomocnik/"):         # dodatek w Twojej przeglądarce; strony internetowe nie podrobią nagłówka Origin
            if r.headers.get("origin") != dodatek:
                return JSONResponse({"blad": "Tu ma dostęp tylko pomocnik Aplikatora"}, status_code=403)
        elif r.method not in ("GET", "HEAD") and not secrets.compare_digest(r.headers.get("x-aplikator", ""), token):
            return JSONResponse({"blad": "Odśwież stronę i spróbuj ponownie"}, status_code=403)
        odp = await dalej(r)
        odp.headers["X-Frame-Options"] = "SAMEORIGIN"
        odp.headers["X-Content-Type-Options"] = "nosniff"
        odp.headers["Referrer-Policy"] = "no-referrer"
        odp.headers["Cache-Control"] = "no-store"
        odp.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-src 'self'; object-src 'self'; base-uri 'none'; form-action 'self'"
        return odp

    @app.exception_handler(ZlaZmiana)
    async def _zla(_: Request, e: ZlaZmiana):
        return JSONResponse({"blad": str(e)}, status_code=409)

    @app.exception_handler(ValueError)
    async def _wart(_: Request, e: ValueError):
        return JSONResponse({"blad": str(e)}, status_code=400)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException):
        return JSONResponse({"blad": e.detail}, status_code=e.status_code)

    def jest(oid: int) -> dict[str, Any]:
        o = baza.oferta(oid)
        if not o:
            raise HTTPException(404, "Nie ma takiej oferty")
        return o

    def w_tle(f, *a) -> None:
        threading.Thread(target=f, args=a, daemon=True).start()

    # --- strona ---
    @app.get("/", response_class=HTMLResponse)
    def strona() -> str:
        return _szablony.get_template("index.html").render(token=token, proba=cfg.dry_run)

    app.mount("/static", StaticFiles(directory=_TU / "static"), name="static")

    # --- odczyt ---
    @app.get("/api/stan")
    def api_stan() -> dict[str, Any]:
        ost = {r["rodzaj"]: r for r in baza.wiele("SELECT * FROM przebiegi WHERE koniec IS NOT NULL AND id IN (SELECT MAX(id) FROM przebiegi WHERE koniec IS NOT NULL GROUP BY rodzaj)")}
        auth = GmailAuth(cfg)
        return {"wersja": {"dziala": __version__, "w_folderze": _wersja_w_folderze()}, "liczniki": baza.liczniki(), "statusy": STATUSY, "do_sprawdzenia": baza.jeden("SELECT COUNT(*) n FROM maile WHERE stan='do_sprawdzenia'")["n"],
                "postep": pipeline.POSTEP, "ostatnie": ost, "nastepne": stan["harmonogram"].nastepne() if stan["harmonogram"] else {}, "proba": cfg.dry_run, "przyklad": cfg.przykladowe_dane,
                "autostart": {"dostepny": False} if cfg.dry_run else autostart.stan(cfg.katalog),
                "llm": LLM(cfg).stan(), "do_przepisania": len(pipeline.do_przepisania(baza)),
                "powiadomienia": kanaly_telefonu(cfg), "jooble": bool(cfg.env("JOOBLE_KLUCZ")),
                "okno": formularz.stan_okna(cfg),
                "pomocnik": {"wersja": przekazanie.wersja_pomocnika(), "folder": str(przekazanie.FOLDER),
                             "oferty": baza.jeden("SELECT COUNT(*) n FROM oferty WHERE status IN ('czeka_na_decyzje','blad','do_recznego') AND json_extract(aplikuj, '$.rodzaj') IN ('pracuj','strona')")["n"]},
                "poczta": {"gotowa": klient(cfg) is not None, "gmail_api": auth.skonfigurowane, "polaczone": auth.polaczone}, "smtp": cfg.smtp_gotowy}

    @app.get("/api/oferty")
    def api_oferty(status: str = "czeka_na_decyzje", q: str = "") -> list[dict[str, Any]]:
        war, par = [], []
        if status and status != "wszystkie":
            if status not in STATUSY:
                raise HTTPException(400, "Nieznany status")
            war.append("status=?")
            par.append(status)
        if q.strip():
            war.append("(tytul LIKE ? OR firma LIKE ?)")
            par += [f"%{q.strip()}%"] * 2
        kol = "id, tytul, firma, lokalizacja, tryb, umowa, stawka, zrodlo, znaleziono, wygasa, status, powod, kategoria, priorytet, punkty, za, ryzyka, wysylka, zmiana_statusu, mail_url, obejrzane_przeze_mnie, adres, fakty, pdf_wyslany"
        porz = "priorytet ASC, punkty DESC, id DESC" if status == "czeka_na_decyzje" else "zmiana_statusu DESC, id DESC"
        w = baza.wiele(f"SELECT {kol} FROM oferty" + (" WHERE " + " AND ".join(war) if war else "") + f" ORDER BY {porz} LIMIT 600", *par)
        jeszcze_student = date.today() <= koniec_studiow(cfg)
        paczki, m = {}, paczka.master(cfg, baza)
        for i in range(0, len(w), 500):
            ids = [r["id"] for r in w[i:i + 500]]
            paczki |= {p["oferta_id"]: p for p in baza.wiele(f"SELECT oferta_id, cv, autorzy FROM paczki WHERE oferta_id IN ({','.join('?' * len(ids))})", *ids)}
        for r in w:
            r["autorzy"] = autorzy.skrot(paczki[r["id"]], m) if r["id"] in paczki else None
            r["portal"] = nazwy_zrodel.get(r["zrodlo"], r["zrodlo"])
            fakty = r.pop("fakty") or {}
            r["student"] = jeszcze_student and bool(fakty.get("student"))
            r["mogla_dojsc"] = r["status"] == "blad" and bool(r.pop("pdf_wyslany"))
            r["kategoria_nazwa"] = KATEGORIE.get(r["kategoria"], ("",))[0]
        return w

    @app.get("/api/oferty/{oid}")
    def api_oferta(oid: int) -> dict[str, Any]:
        o = jest(oid)
        if not o["obejrzane_przeze_mnie"]:
            baza.zapisz_pola(oid, obejrzane_przeze_mnie=1)
        o["portal"] = nazwy_zrodel.get(o["zrodlo"], o["zrodlo"])
        o["kategoria_nazwa"] = KATEGORIE.get(o["kategoria"], ("",))[0]
        o["sposob"] = wysylka.sposob(cfg, o)
        o["linki"] = baza.wiele("SELECT zrodlo, adres FROM linki WHERE oferta_id=?", oid)
        for l in o["linki"]:
            l["portal"] = nazwy_zrodel.get(l["zrodlo"], l["zrodlo"])
        p = baza.paczka(oid)
        return {"oferta": o, "historia": baza.historia(oid), "pytania": baza.pytania(oid), "paczka": _podglad(p, o) if p else None,
                "wyslana": o["status"] in WYSLANE}

    def _podglad(p: dict[str, Any], o: dict[str, Any]) -> dict[str, Any]:
        """Paczka z oznaczonymi różnicami względem Master CV. HTML jest już zabezpieczony (escape)."""
        m = paczka.master(cfg, baza)
        doc = p["cv"]
        jez, kat = p["jezyk"], o["kategoria"]

        kto = (p["autorzy"] or {}).get("kto", {})

        def frag(x: dict[str, Any]) -> dict[str, Any]:
            wzor = cvmod.wzorzec(x["src"], m, jez, kat)
            # Umiejętności to lista z Master CV w innej kolejności: porównujemy same słowa
            return {"src": x["src"], "tekst": x["tekst"], "html": cvmod.wyroznij(x["tekst"], "" if x["src"].startswith("um.") or x["src"] in ("edu", "kursy", "zainteresowania") else wzor, m),
                    "nazwa": x.get("nazwa") or x.get("tytul") or "", "kto": kto.get(x["src"], "automat")}
        sek = [{"tytul": cvmod.TYTULY[jez]["podsumowanie"], "rodzaj": "lista", "pozycje": [{"punkty": [frag(doc["podsumowanie"])]}]}]
        for s in doc["sekcje"]:
            poz = []
            for x in s["pozycje"]:
                if "punkty" in x:
                    poz.append({"naglowek": x.get("rola") or x.get("nazwa"), "dopisek": x.get("firma") or x.get("technologie", ""), "okres": x.get("okres", ""), "punkty": [frag(y) for y in x["punkty"]]})
                else:
                    poz.append({"punkty": [frag(x)]})
            sek.append({"tytul": s["tytul"], "rodzaj": s["rodzaj"], "pozycje": poz})
        if doc.get("stopka"):
            sek.append({"tytul": cvmod.TYTULY[jez]["dodatkowe"], "rodzaj": "grupy", "pozycje": [{"punkty": [frag(x)]} for x in doc["stopka"]]})
        nowe_w = cvmod.nowe_w_wiadomosci(p["wiadomosc"], m, f"{o['tytul']} {o['firma']}")
        # Dlaczego wiadomości nie napisał model: słowa, na których zatrzymała ją kontrola, w oryginalnej pisowni
        wyp = (doc.get("wypadlo") or {}).get("wiadomosc") if kto.get("wiadomosc", "automat") == "automat" else None
        odpadlo = [cvmod.jak_w_tekscie(x, wyp["tekst"]) for x in wyp["slowa"][:6]] if wyp else []
        return {"wersja": p["wersja"], "jezyk": jez, "autor": p["autor"], "utworzono": p["utworzono"], "temat": p["temat"], "wiadomosc": p["wiadomosc"],
                "autorzy": autorzy.skrot(p, m) | {"powod": (p["autorzy"] or {}).get("powod", ""), "odpadlo": odpadlo},
                "nowe_w_wiadomosci": nowe_w, "limit": wmod.limit((o["aplikuj"] or {}).get("rodzaj", "")), "odpowiedzi": p["odpowiedzi"], "braki": [x for x in p["braki"] if not m.zna(x)], "plik": Path(p["pdf"]).name, "sciezka_pdf": str(cfg.dane_dir / p["pdf"]), "sekcje": sek}

    @app.get("/api/oferty/{oid}/cv.pdf")
    def api_pdf(oid: int) -> FileResponse:
        p = baza.paczka(oid)
        plik = cfg.dane_dir / p["pdf"] if p else None
        if not plik or not plik.exists():
            raise HTTPException(404, "Nie ma jeszcze CV do tej oferty")
        return FileResponse(plik, media_type="application/pdf", filename=plik.name, content_disposition_type="inline")

    @app.get("/api/oferty/{oid}/wyslane.pdf")
    def api_wyslane(oid: int) -> FileResponse:
        o = jest(oid)
        plik = (cfg.dane_dir / o["pdf_wyslany"]).resolve() if o["pdf_wyslany"] else None
        if not plik or not plik.exists() or not plik.is_relative_to(cfg.dane_dir.resolve()):
            raise HTTPException(404, "Do tej aplikacji nie ma zapisanego pliku")
        return FileResponse(plik, media_type="application/pdf", filename=plik.name, content_disposition_type="inline")

    @app.get("/api/maile")
    def api_maile() -> dict[str, Any]:
        return {"maile": baza.wiele("SELECT * FROM maile WHERE stan='do_sprawdzenia' ORDER BY czas DESC LIMIT 200"),
                "aplikacje": baza.wiele(f"SELECT id, tytul, firma, status FROM oferty WHERE status IN ({','.join('?' * len(WYSLANE))}) ORDER BY firma", *WYSLANE)}

    # --- decyzje ---
    @app.post("/api/oferty/{oid}/wyslij")
    def api_wyslij(oid: int, d: Wyslij) -> dict[str, Any]:
        """Jedyne miejsce, które uruchamia wysyłkę. Jedno kliknięcie, jedna oferta, jedna wersja."""
        o = jest(oid)
        if powod := wysylka.przeszkoda(cfg, o):
            raise ZlaZmiana(powod)
        s = wysylka.sposob(cfg, o)
        w_przegladarce = s["tryb"] == "przegladarka" and not cfg.dry_run
        t = baza.zgoda(oid, d.wersja)
        # Dla Twojej przeglądarki tylko przygotowuje dane, więc bez czekania: formularz otwiera strona aplikacji w nowej karcie
        (w_tle if not w_przegladarce else lambda f, *a: f(*a))(wysylka.wyslij, cfg, baza, t)
        return {"ok": True, "otworz": s["adres"] if w_przegladarce and baza.oferta(oid)["status"] == "do_recznego" else ""}

    # --- dodatek, który wypełnia formularze w Twojej przeglądarce ---
    @app.post("/api/pomocnik/{co}")
    def api_pomocnik(co: str, d: Pomocnik) -> Any:
        if co == "jestem":
            return {"wersja": przekazanie.wersja_pomocnika()}
        z = przekazanie.znajdz(d.adres, d.oid, d.reczna)
        if co == "zadanie":
            if z:
                z.pomocnik = d.wersja
            return przekazanie.opis(z) if z else None
        if not z:
            raise ZlaZmiana("Ta oferta nie czeka już na wysłanie. Kliknij przy niej „Wyślij” jeszcze raz")
        if co == "plan":
            if z.pomocnik and z.pomocnik != przekazanie.wersja_pomocnika():          # stara wersja mogłaby np. zostawić w formularzu złe CV
                log.warning("Pomocnik w przeglądarce ma wersję %s zamiast %s, więc nie wypełnia oferty %s", z.pomocnik, przekazanie.wersja_pomocnika(), z.oid)
                raise ZlaZmiana("w przeglądarce działa stara wersja pomocnika. Wejdź na chrome://extensions, kliknij strzałkę odświeżania przy „Aplikator: pomocnik formularzy”, a potem odśwież tę stronę")
            return przekazanie.plan(cfg, z, d.adres, d.pola, d.przyciski, d.konto, d.cv)
        if co == "plik":
            return przekazanie.plik(z)
        if co == "wyslana":
            przekazanie.zakoncz(baza, z, d.dowod)
            return {"ok": True}
        raise HTTPException(404, "Nie ma takiej funkcji")

    @app.post("/api/oferty/{oid}/nie-wysylaj")
    def api_nie(oid: int) -> dict[str, Any]:
        o = jest(oid)
        if o["wysylka"]:
            raise ZlaZmiana("Ta aplikacja właśnie się wysyła")
        if o["status"] in WYSLANE:
            raise ZlaZmiana("Ta aplikacja jest już wysłana")
        baza.status(oid, "nie_wysylaj", "Twoja decyzja: nie wysyłaj")
        return {"ok": True}

    @app.post("/api/oferty/{oid}/przywroc")
    def api_przywroc(oid: int) -> dict[str, Any]:
        o = jest(oid)
        if o["status"] not in ("nie_wysylaj", "odfiltrowana", "blad", "do_recznego"):
            raise ZlaZmiana("Tej oferty nie można przywrócić")
        baza.status(oid, "czeka_na_decyzje", porzadki.PRZYWROCONA, powod="")
        if o["status"] == "odfiltrowana":
            w_tle(_dociagnij, oid)
        return {"ok": True}

    def _dociagnij(oid: int) -> None:
        """Odfiltrowana oferta mogła nie mieć szczegółów, więc pobieramy je i składamy CV."""
        try:
            pipeline.odswiez(cfg, baza, oid)
        except Exception as e:
            log.warning("Oferta %s: %s", oid, e)
        paczka.przygotuj(cfg, baza, oid, LLM(cfg), nadpisz=False)

    @app.post("/api/oferty/{oid}/wyslana-recznie")
    def api_recznie(oid: int) -> dict[str, Any]:
        o, p = jest(oid), baza.paczka(oid)
        if o["wysylka"] or o["status"] not in ("do_recznego", "czeka_na_decyzje", "blad"):
            raise ZlaZmiana("Tej oferty nie można teraz oznaczyć jako wysłanej")
        if p and (cfg.dane_dir / p["pdf"]).exists():
            baza.zapisz_pola(oid, pdf_wyslany=wysylka.zachowaj_pdf(cfg, oid, cfg.dane_dir / p["pdf"]))
        baza.status(oid, "wyslana", "Wysłana ręcznie przez Ciebie", powod="")
        przekazanie.usun(oid)
        return {"ok": True}

    # --- przygotowanie i edycja ---
    @app.post("/api/oferty/{oid}/przygotuj")
    def api_przygotuj(oid: int) -> dict[str, Any]:
        jest(oid)
        paczka.przygotuj(cfg, baza, oid, LLM(cfg, recznie=True))
        return api_oferta(oid)

    @app.post("/api/oferty/{oid}/edytuj")
    def api_edytuj(oid: int, d: Zmiany) -> dict[str, Any]:
        jest(oid)
        paczka.edytuj(cfg, baza, oid, d.zmiany)
        return api_oferta(oid)

    @app.post("/api/oferty/{oid}/pytania/{pid}")
    def api_pytanie(oid: int, pid: int, d: Odpowiedz) -> dict[str, Any]:
        jest(oid)
        baza.odpowiedz(oid, pid, d.odpowiedz.strip(), d.zapamietaj)
        return {"ok": True}

    @app.post("/api/umiejetnosci")
    def api_umiejetnosc(d: Umiejetnosc) -> dict[str, Any]:
        baza.ustaw_umiejetnosc(d.nazwa.strip(), d.stan)
        if d.oferta_id:
            jest(d.oferta_id)
            paczka.dopisz_umiejetnosc(cfg, baza, d.oferta_id, d.nazwa.strip(), d.stan)
            return api_oferta(d.oferta_id)
        return {"ok": True}

    # --- szukanie i poczta ---
    @app.post("/api/szukaj")
    def api_szukaj() -> dict[str, Any]:
        if pipeline.POSTEP["trwa"]:
            raise ZlaZmiana({"cv": "Poczekaj, aż skończę przepisywać CV", "kontrola": "Poczekaj, aż skończę sprawdzać gotowe CV"}.get(pipeline.POSTEP["rodzaj"], "Szukanie już trwa"))
        w_tle(pipeline.szukaj, cfg, baza)
        return {"ok": True}

    @app.post("/api/przepisz")
    def api_przepisz() -> dict[str, Any]:
        """Model redaguje CV do czekających ofert. Niczego nie wysyła: każdą ofertę nadal zatwierdzasz osobno."""
        if not LLM(cfg).gotowy:
            raise ZlaZmiana("Najpierw wpisz klucz do modelu językowego (LLM_KLUCZ w pliku .env)")
        if pipeline.POSTEP["trwa"]:
            raise ZlaZmiana({"cv": "CV już się przepisują", "kontrola": "Poczekaj, aż skończę sprawdzać gotowe CV"}.get(pipeline.POSTEP["rodzaj"], "Poczekaj, aż skończę szukać ofert"))
        w_tle(pipeline.przepisz_cv, cfg, baza)
        return {"ok": True}

    @app.post("/api/przepisz/zatrzymaj")
    def api_przepisz_zatrzymaj() -> dict[str, Any]:
        pipeline.DOSC.set()
        return {"ok": True}

    @app.post("/api/dodaj")
    def api_dodaj(d: Adres) -> dict[str, Any]:
        """Oferta z wklejonego linku."""
        zn = baza.znajdz_url(d.adres)
        if zn:
            return {"id": zn["id"], "status": zn["status"], "znana": True}
        oid = pipeline.dodaj_z_adresu(cfg, baza, d.adres)
        w_tle(paczka.przygotuj, cfg, baza, oid, LLM(cfg), False)
        return {"id": oid, "status": "czeka_na_decyzje"}

    @app.post("/api/poczta")
    def api_poczta() -> dict[str, Any]:
        if klient(cfg) is None:
            raise ZlaZmiana("Poczta nie jest podłączona. Wpisz GMAIL_HASLO_APLIKACJI w pliku .env i uruchom aplikację ponownie")
        return monitor.sprawdz(cfg, baza)

    @app.post("/api/maile/{mid}")
    def api_mail(mid: str, d: Przypisanie) -> dict[str, Any]:
        monitor.przypisz(baza, mid, d.oferta_id, d.status)
        return {"ok": True}

    @app.post("/api/autostart")
    def api_autostart(d: Autostart) -> dict[str, Any]:
        if cfg.dry_run:
            raise ZlaZmiana("W trybie próbnym start z Windowsem jest niedostępny")
        return autostart.ustaw(cfg.katalog, d.wlacz)

    # --- potwierdzenia, które robisz sam ---
    @app.post("/api/przegladarka")
    def api_przegladarka(d: Adres) -> dict[str, Any]:
        w_tle(_okno, d.adres)
        return {"ok": True}

    def _okno(adres: str) -> None:
        try:
            formularz.otworz_okno(cfg, adres)
        except Exception as e:
            log.warning("Okno przeglądarki: %s", e)

    @app.get("/gmail/polacz")
    def gmail_polacz() -> RedirectResponse:
        a = GmailAuth(cfg)
        if not a.skonfigurowane:
            raise HTTPException(400, "Wpisz GMAIL_CLIENT_ID i GMAIL_CLIENT_SECRET w pliku .env")
        adres, stan["oauth"] = a.adres_logowania(f"http://127.0.0.1:{port}/gmail/powrot")
        return RedirectResponse(adres)

    @app.get("/gmail/powrot")
    def gmail_powrot(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
        s, stan["oauth"] = stan["oauth"], None
        if error or not s or not secrets.compare_digest(state, s["stan"]) or not re.fullmatch(r"[\w./~-]+", code):
            raise HTTPException(400, "Połączenie z Gmailem nie doszło do skutku. Spróbuj jeszcze raz")
        try:
            GmailAuth(cfg).odbierz(code, s)
        except BladPoczty as e:
            raise HTTPException(400, str(e)) from e
        w_tle(monitor.sprawdz, cfg, baza)
        return RedirectResponse("/")

    return app
