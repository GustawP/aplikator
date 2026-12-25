"""Pobieranie stron: najpierw zwykłe zapytanie HTTP, a gdy portal go nie obsłuży, prawdziwa przeglądarka.

Przeglądarka ma stały profil w data/przegladarka, więc raz zalogowana sesja zostaje.
Gdy strona pokazuje CAPTCHA, aplikacja nic z nią nie robi, tylko zgłasza to Tobie.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .config import Config

log = logging.getLogger("aplikator.pobieranie")

# Jeden profil przeglądarki = jeden proces naraz (szukanie, wysyłka i okno logowania dzielą tę blokadę).
BLOKADA_PROFILU = threading.Lock()
CZEKASZ_NA_PROFIL = threading.Event()       # kliknąłeś coś, co potrzebuje przeglądarki, a ma ją szukanie
SZUKANIE_MA_PROFIL = threading.Event()


def wez_profil(sekundy: float = 60) -> bool:
    """Przeglądarka dla tego, co właśnie kliknąłeś. Trwające szukanie oddaje ją po stronie, którą akurat czyta."""
    CZEKASZ_NA_PROFIL.set()
    try:
        return BLOKADA_PROFILU.acquire(timeout=sekundy)
    finally:
        CZEKASZ_NA_PROFIL.clear()

_CAPTCHA = re.compile(r"captcha|cf-challenge|challenge-platform|just a moment|verify (that )?you are (a )?human|px-captcha|datadome|"
                      r"potwierd\w+,? (że|ze) (nie )?jeste\w+ (robotem|człowiekiem)|unusual traffic|nietypowy ruch", re.I)


class BladPobierania(Exception):
    pass


class PotrzebnaInterwencja(BladPobierania):
    """Strona chce potwierdzenia od człowieka albo logowania."""

    def __init__(self, komunikat: str, adres: str = ""):
        super().__init__(komunikat)
        self.adres = adres


def wyglada_na_captcha(html: str) -> bool:
    if not html:
        return False
    poczatek = html[:6000]
    if len(html) < 15000 and _CAPTCHA.search(html):
        return True
    return bool(re.search(r"<title>\s*(just a moment|attention required|access denied|verify)", poczatek, re.I))


class ProfilZajety(BladPobierania):
    """Profil aplikacji jest otwarty w innym oknie Chrome."""


def profil_zajety(cfg: Config) -> bool:
    """Czy profil aplikacji jest teraz otwarty w Chrome, np. w oknie logowania, które zostało po poprzednim uruchomieniu aplikacji.
    Kolejny Chrome na tym samym profilu nie wstaje, tylko dokłada pustą kartę „about:blank” w tamtym oknie."""
    if sys.platform == "win32":
        try:                            # Chrome trzyma ten plik otwarty na wyłączność i kasuje go przy zamknięciu
            with open(cfg.profil_dir / "lockfile", "r+b"):
                return False
        except FileNotFoundError:
            return False
        except OSError:
            return True
    try:                                # Linux i macOS: dowiązanie „komputer-numer procesu”
        os.kill(int(os.readlink(cfg.profil_dir / "SingletonLock").rsplit("-", 1)[1]), 0)
        return True
    except (OSError, ValueError, IndexError):
        return False


def czekaj_na_profil(cfg: Config, sekundy: float) -> bool:
    """Poprzednie okno zwalnia profil dopiero chwilę po zamknięciu."""
    koniec = time.monotonic() + sekundy
    while profil_zajety(cfg):
        if time.monotonic() > koniec:
            return False
        time.sleep(0.3)
    return True


def otworz_kontekst(pw, cfg: Config, widoczna: bool):
    """Uruchamia Chrome (albo Edge, albo Chromium z Playwright) ze stałym profilem."""
    cfg.profil_dir.mkdir(parents=True, exist_ok=True)
    if not czekaj_na_profil(cfg, 6):
        raise ProfilZajety("Otwarte jest okno Chrome należące do aplikacji. Zamknij je całe, ze wszystkimi kartami")
    ostatni: Exception | None = None
    for kanal in ("chrome", "msedge", None):
        try:
            # Bez --restore-last-session Chrome przy każdym starcie kasuje sesje, które portal trzyma tylko do zamknięcia okna
            return pw.chromium.launch_persistent_context(
                str(cfg.profil_dir), channel=kanal, headless=not widoczna, locale="pl-PL", args=["--restore-last-session"],
                timezone_id="Europe/Warsaw", viewport={"width": 1280, "height": 900}, accept_downloads=False)
        except Exception as e:
            if not re.search(r"is not found|Executable doesn't exist", str(e)):
                raise BladPobierania(f"Przeglądarka się nie uruchomiła ({str(e).splitlines()[0][:200]})") from e
            ostatni = e         # tej przeglądarki nie ma na komputerze, próbujemy następnej
    raise BladPobierania(f"Nie udało się uruchomić przeglądarki. Zainstaluj Chrome albo uruchom: playwright install chromium ({ostatni})")


def czysta_strona(ctx: Any) -> Any:
    """Jedna nowa karta. Zamyka karty z poprzedniego razu, które Chrome otwiera razem z zapamiętaną sesją."""
    s = ctx.new_page()
    s.wait_for_timeout(1000)
    for inna in ctx.pages:
        if inna is not s:
            try:
                inna.close()
            except Exception as e:
                log.debug("Zamykanie karty: %s", e)
    return s


def zamknij_kontekst(ctx: Any) -> None:
    """Zostawia pustą kartę, żeby następnym razem nie otworzyła się strona z tego przebiegu."""
    try:
        for s in ctx.pages[1:]:
            s.close()
        if ctx.pages:
            ctx.pages[0].goto("about:blank")
    except Exception as e:
        log.debug("Zamykanie przeglądarki: %s", e)
    ctx.close()


def program_przegladarki() -> str:
    """Ścieżka do tej samej przeglądarki, którą uruchamia Playwright: Chrome, a gdy go nie ma, Edge."""
    if sys.platform == "win32":
        for program in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
            for zmienna in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
                if (katalog := os.environ.get(zmienna)) and (plik := Path(katalog) / program).exists():
                    return str(plik)
    elif sys.platform == "darwin":
        for plik in (Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")):
            if plik.exists():
                return str(plik)
    for nazwa in ("google-chrome", "google-chrome-stable", "microsoft-edge", "chromium", "chromium-browser"):
        if znaleziony := shutil.which(nazwa):
            return znaleziony
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        return pw.chromium.executable_path


class Pobieracz:
    """Jeden na przebieg szukania. Używać jako: with Pobieracz(cfg) as p: ..."""

    def __init__(self, cfg: Config, klient: httpx.Client | None = None, bez_przerw: bool = False):
        self.cfg = cfg
        self.klient = klient or httpx.Client(
            timeout=25, follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Aplikator/1.0 (osobiste narzedzie do szukania stazu)",
                     "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.7"})
        self.bez_przerw = bez_przerw
        self._ostatnio: dict[str, float] = {}
        self._tylko_przegladarka: set[str] = set()
        self._pw = self._ctx = self._strona = None
        self._ma_blokade = False
        self._nie_wstala: BladPobierania | None = None

    def __enter__(self) -> "Pobieracz":
        return self

    def __exit__(self, *_: Any) -> None:
        self.zamknij()

    def zamknij(self) -> None:
        self._zamknij_przegladarke()
        self.klient.close()

    def _zamknij_przegladarke(self) -> None:
        try:
            if self._ctx:
                zamknij_kontekst(self._ctx)
            if self._pw:
                self._pw.stop()
        except Exception as e:
            log.debug("Zamykanie przeglądarki: %s", e)
        finally:
            self._pw = self._ctx = self._strona = None
            if self._ma_blokade:
                self._ma_blokade = False
                SZUKANIE_MA_PROFIL.clear()
                BLOKADA_PROFILU.release()

    # --- tempo ---
    def _odczekaj(self, host: str) -> None:
        if self.bez_przerw:
            return
        a, b = (self.cfg.get("szukanie.przerwa") or [1.5, 4.0])[:2]
        minelo = time.monotonic() - self._ostatnio.get(host, 0)
        czekaj = random.uniform(float(a), float(b)) - minelo
        if self._ostatnio.get(host) and czekaj > 0:
            time.sleep(czekaj)
        self._ostatnio[host] = time.monotonic()

    # --- pobieranie ---
    def tekst(self, url: str, *, metoda: str = "GET", json_body: Any = None, naglowki: dict | None = None,
              przegladarka: str = "auto") -> str:
        """przegladarka: 'auto' (HTTP, potem przeglądarka), 'nie', 'tak'."""
        host = httpx.URL(url).host
        if przegladarka != "tak" and host not in self._tylko_przegladarka:
            powod = ""
            for proba in range(3):
                self._odczekaj(host)
                try:
                    r = self.klient.request(metoda, url, json=json_body, headers=naglowki)
                    if r.status_code in (403, 401, 429, 503) or (r.status_code == 200 and wyglada_na_captcha(r.text)):
                        powod = f"HTTP {r.status_code}"
                        break
                    if r.status_code >= 500:
                        powod = f"HTTP {r.status_code}"
                        time.sleep(0 if self.bez_przerw else 1.5 * (proba + 1))
                        continue
                    if r.status_code >= 400:
                        raise BladPobierania(f"{host} odpowiedział kodem {r.status_code}")
                    return r.text
                except httpx.HTTPError as e:
                    powod = type(e).__name__
                    time.sleep(0 if self.bez_przerw else 1.5 * (proba + 1))
            if przegladarka == "nie":
                raise BladPobierania(f"{host} nie odpowiada ({powod})")
            log.info("%s: zwykłe zapytanie nie przeszło (%s), otwieram w przeglądarce", host, powod)
            self._tylko_przegladarka.add(host)
        return self._z_przegladarki(url, metoda, json_body, naglowki)

    def json(self, url: str, **kw: Any) -> Any:
        kw.setdefault("naglowki", {"Accept": "application/json"})
        t = self.tekst(url, **kw)
        try:
            return json.loads(t)
        except json.JSONDecodeError as e:
            raise BladPobierania(f"{httpx.URL(url).host} nie zwrócił danych JSON") from e

    def _przegladarka(self):
        if self._nie_wstala:
            raise self._nie_wstala
        if self._strona is not None and CZEKASZ_NA_PROFIL.is_set():
            self._zamknij_przegladarke()        # Twoje kliknięcie ma pierwszeństwo, szukanie wróci do przeglądarki po nim
            time.sleep(1)
        if self._strona is None:
            from playwright.sync_api import sync_playwright
            if not BLOKADA_PROFILU.acquire(timeout=120):
                self._nie_wstala = BladPobierania("Przeglądarka aplikacji jest zajęta")
                raise self._nie_wstala
            self._ma_blokade = True
            SZUKANIE_MA_PROFIL.set()
            self._pw = sync_playwright().start()
            try:
                self._ctx = otworz_kontekst(self._pw, self.cfg, widoczna=bool(self.cfg.get("szukanie.widoczna_przegladarka", False)))
            except BladPobierania as e:
                self._nie_wstala = e            # w tym przebiegu nie próbujemy drugi raz, a „Wyślij” nie czeka na zwolnienie blokady
                self._zamknij_przegladarke()
                raise
            self._strona = czysta_strona(self._ctx)
        return self._strona

    def _z_przegladarki(self, url: str, metoda: str, json_body: Any, naglowki: dict | None) -> str:
        s = self._przegladarka()
        u = httpx.URL(url)
        self._odczekaj(u.host + "#p")
        try:
            if metoda == "GET" and not (naglowki or {}).get("Accept", "").startswith("application/json"):
                odp = s.goto(url, wait_until="domcontentloaded", timeout=45000)
                s.wait_for_timeout(1200)
                tresc = s.content()
                kod = odp.status if odp else 0
            else:
                # Zapytanie do API portalu z poziomu jego własnej strony
                if httpx.URL(s.url or "about:blank").host != u.host:
                    s.goto(f"{u.scheme}://{u.host}/", wait_until="domcontentloaded", timeout=45000)
                    s.wait_for_timeout(1200)
                wynik = s.evaluate(
                    """async ([url, metoda, cialo]) => {
                        const r = await fetch(url, {method: metoda, headers: {'Accept': 'application/json', ...(cialo ? {'Content-Type': 'application/json'} : {})},
                                                    body: cialo ? JSON.stringify(cialo) : undefined});
                        return [r.status, await r.text()];
                    }""", [url, metoda, json_body])
                kod, tresc = wynik
        except BladPobierania:
            raise
        except Exception as e:
            raise BladPobierania(f"{u.host}: strona się nie wczytała ({type(e).__name__})") from e
        if wyglada_na_captcha(tresc) or kod in (403, 429):
            raise PotrzebnaInterwencja(f"{u.host} prosi o potwierdzenie, że jesteś człowiekiem", url)
        if kod >= 400:
            raise BladPobierania(f"{u.host} odpowiedział kodem {kod}")
        return tresc
