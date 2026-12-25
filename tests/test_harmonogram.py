"""Nadrabianie szukania i start z Windowsem."""
from datetime import datetime

import pytest

from app import autostart
from app.harmonogram import Harmonogram


@pytest.fixture
def h(cfg, baza):
    kolejnosc = []

    def zadanie(rodzaj):
        def f():
            kolejnosc.append(rodzaj)
            with baza.tx() as c:
                c.execute("INSERT INTO przebiegi(rodzaj, start, koniec) VALUES(?,?,?)", (rodzaj, h.teraz.isoformat(), h.teraz.isoformat()))
        return f
    h = Harmonogram(cfg, baza, {r: (lambda: True, zadanie(r)) for r in ("poczta", "szukanie")}, internet=lambda: h.siec)
    h.siec, h.kolejnosc = True, kolejnosc

    def o(tekst):
        h.teraz = datetime.fromisoformat(tekst)
        return h.tyk(h.teraz)
    h.o = o
    return h


def test_nadrabia_po_wlaczeniu_i_po_uspieniu(h):
    assert h.o("2026-12-24T10:05") == ["poczta", "szukanie"]        # pierwszy start: od razu, najpierw poczta
    assert h.o("2026-12-24T10:06") == []
    assert h.o("2026-12-24T12:00") == ["poczta"] and h.o("2026-12-24T13:00") == ["szukanie"]
    assert h.o("2026-12-25T15:40") == ["poczta", "szukanie"]        # laptop spał od 13:00: jeden przebieg, nie cztery
    assert h.o("2026-12-25T15:41") == []


def test_przed_pierwsza_godzina_liczy_sie_wczoraj(h, baza):
    h.o("2026-12-24T19:00")
    assert h.o("2026-12-25T07:00") == ["poczta"] and h.o("2026-12-25T08:30") == ["poczta", "szukanie"]      # poczta: 20:00 i 8:00


def test_bez_internetu_czeka(h):
    h.siec = False
    assert h.o("2026-12-24T10:05") == []
    h.siec = True
    assert h.o("2026-12-24T10:07") == ["poczta", "szukanie"]


def test_przerwany_przebieg_jest_powtarzany(h, baza):
    baza.przebieg("szukanie")       # zaczęty i niedokończony, bo aplikacja została zamknięta
    assert "szukanie" in h.o("2030-01-01T10:00")


def test_wylaczone_godziny_i_niepodlaczona_poczta(cfg, baza):
    cfg._ustaw("szukanie.godziny", [])
    h = Harmonogram(cfg, baza, {"poczta": (lambda: False, None), "szukanie": (lambda: True, None)}, internet=lambda: True)
    assert h.tyk(datetime(2026, 12, 24, 10)) == [] and list(h.nastepne(datetime(2026, 12, 24, 10))) == ["poczta"]


def test_nastepne(h):
    assert h.nastepne(datetime(2026, 12, 24, 10)) == {"poczta": "2026-12-24T12:00:00", "szukanie": "2026-12-24T13:00:00"}
    assert h.nastepne(datetime(2026, 12, 24, 23)) == {"poczta": "2026-12-25T08:00:00", "szukanie": "2026-12-25T08:30:00"}


def test_autostart(tmp_path, monkeypatch):
    kat = tmp_path / "Mój folder 100%" / "aplikator"
    assert autostart.stan(kat) == {"dostepny": False, "wlaczony": False}
    with pytest.raises(ValueError):
        autostart.ustaw(kat, True)
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    assert autostart.ustaw(kat, True) == {"dostepny": True, "wlaczony": True}
    [p] = (tmp_path / "AppData").rglob("Aplikator.cmd")
    t = p.read_bytes().decode("utf-8")
    assert t.startswith("@chcp 65001") and "100%%" in t and t.endswith('start.bat" --bez-okna\r\n') and "--dry-run" not in t
    assert autostart._tresc(autostart.Path("aplikator")).startswith("@start")           # zwykła ścieżka: bez zmiany kodowania
    assert autostart.stan(tmp_path / "inne miejsce")["wlaczony"] is False            # folder przeniesiony: trzeba włączyć jeszcze raz
    assert autostart.ustaw(kat, False)["wlaczony"] is False and not p.exists()


def test_tryb_probny_ma_osobny_port_i_dane(cfg):
    from app.config import Config
    p = Config(cfg.katalog, dry_run=True)
    assert p.port == cfg.port + 1 and p.baza != cfg.baza and p.profil_dir != cfg.profil_dir
