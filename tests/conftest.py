import json
import re
import socket
import sys
from pathlib import Path

import pytest

GLOWNY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(GLOWNY))

from app.config import Config          # noqa: E402
from app.db import Baza                # noqa: E402
from app.oferta import Oferta          # noqa: E402


@pytest.fixture(autouse=True)
def bez_sieci(monkeypatch):
    """Żaden test nie łączy się z niczym poza tym komputerem."""
    polacz = socket.socket.connect

    def connect(s, adres):
        if s.family in (socket.AF_INET, socket.AF_INET6) and adres[0] not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"Test próbował połączyć się z {adres[0]}")
        return polacz(s, adres)
    monkeypatch.setattr(socket.socket, "connect", connect)
    for z in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(z, raising=False)
        monkeypatch.delenv(z.lower(), raising=False)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """Osobny katalog z danymi przykładowej osoby, bez kluczy i bez sieci."""
    monkeypatch.setattr("app.llm._PRZERWY", {})
    monkeypatch.setattr("app.llm._KLUCZ", {"dziala": False, "blad": "", "konto": False})
    for k in ("LLM_DOSTAWCA", "LLM_KLUCZ", "LLM_MODEL", "GMAIL_HASLO_APLIKACJI", "GMAIL_CLIENT_ID", "TELEGRAM_TOKEN", "DISCORD_WEBHOOK", "JOOBLE_KLUCZ"):
        monkeypatch.delenv(k, raising=False)
    for n in ("config", "master_cv"):
        tresc = (GLOWNY / f"{n}.example.yaml").read_text(encoding="utf-8")
        (tmp_path / f"{n}.yaml").write_text(re.sub(r"(?m)^ *przyklad: true\n", "", tresc), encoding="utf-8")      # udaje, że to już dane użytkownika
    (tmp_path / ".env").write_text("GMAIL_ADRES=jan.przykladowy@example.com\n", encoding="utf-8")
    return Config(tmp_path)


@pytest.fixture
def baza(cfg):
    return Baza(cfg.baza)


@pytest.fixture
def oferta():
    def zrob(**kw):
        d = dict(url="https://www.pracuj.pl/praca/stazysta-it,oferta,1001", tytul="Stażysta w Dziale IT (Service Desk)", firma="Przykład Sp. z o.o.",
                 lokalizacja="Warszawa", zrodlo="pracuj", portal_id="1001", umowa=["umowa zlecenie"], poziom=["praktykant / stażysta"], jezyk="pl",
                 tresc="Nasze wymagania\n• Podstawowa znajomość systemów Windows\n• Znajomość Active Directory\nTo oferujemy\n• Płatny staż",
                 sekcje={"wymaga": ["Podstawowa znajomość systemów Windows", "Znajomość Active Directory"], "mile_widziane": ["PowerShell"],
                         "oczekuje": ["Wsparcie użytkowników"], "oferuje": ["Płatny staż"]},
                 aplikuj={"rodzaj": "pracuj", "adres": "https://www.pracuj.pl/aplikuj/x,oferta,1001"}, ma_szczegoly=True)
        d.update(kw)
        return Oferta(**d)
    return zrob


@pytest.fixture
def w_bazie(cfg, baza, oferta):
    """Oferta czekająca na decyzję, z gotowym CV."""
    from app.filtry import ocen
    from app.paczka import przygotuj

    def zrob(**kw):
        o = oferta(**kw)
        w = ocen(o, cfg)
        oid = baza.dodaj(o, "czeka_na_decyzje", wynik=w)
        przygotuj(cfg, baza, oid)
        return oid
    return zrob


@pytest.fixture(scope="session", autouse=True)
def _drukarka():
    yield
    from app.pdf import DRUKARKA
    DRUKARKA.zamknij()


def next_data(klucz, dane):
    return ('<html><head></head><body><script id="__NEXT_DATA__" type="application/json">' + json.dumps(
        {"props": {"pageProps": {"dehydratedState": {"queries": [{"queryKey": [klucz], "state": {"data": dane}}]}}}}, ensure_ascii=False) + "</script></body></html>")
