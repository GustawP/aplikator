"""Najważniejsza zasada: nic nie wychodzi bez kliknięcia „Wyślij” przy tej jednej ofercie."""
import ast
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import KATALOG, Config
from app.db import Baza, ZlaZmiana
from app.paczka import edytuj, przygotuj
from app.submit import wysylka
from app.submit.formularz import WynikWysylki
from app.web.serwer import utworz


@pytest.fixture
def w_bazie(w_bazie):
    """Oferta z formularzem, który aplikacja wysyła sama do końca."""
    return lambda **kw: w_bazie(**{"aplikuj": {"rodzaj": "erecruiter", "adres": "https://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx"}, **kw})


@pytest.fixture
def wyjscia(monkeypatch):
    """Podmienia oba wyjścia na świat i zapisuje, co by poszło."""
    w = []
    monkeypatch.setattr(wysylka, "wyslij_formularzem", lambda cfg, adres, k, pdf, **kw: (w.append(("formularz", adres, pdf.name)), kw["po_wyniku"](WynikWysylki("wyslana", "ok"))))
    monkeypatch.setattr(wysylka, "_email", lambda cfg, adres, p, pdf: (w.append(("email", adres, pdf.name)), WynikWysylki("wyslana", "ok"))[1])
    return w


def test_bez_zgody_nic_nie_wychodzi(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    with pytest.raises(ZlaZmiana):
        wysylka.wyslij(cfg, baza, "zmyslony-token")
    assert wyjscia == [] and baza.oferta(oid)["status"] == "czeka_na_decyzje"


def test_klikniecie_wysyla_raz_te_wersje(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    t = baza.zgoda(oid, baza.paczka(oid)["wersja"])
    with pytest.raises(ZlaZmiana):                      # drugie kliknięcie
        baza.zgoda(oid, baza.paczka(oid)["wersja"])
    wysylka.wyslij(cfg, baza, t)
    with pytest.raises(ZlaZmiana):                      # ta sama zgoda drugi raz
        wysylka.wyslij(cfg, baza, t)
    o = baza.oferta(oid)
    assert len(wyjscia) == 1 and o["status"] == "wyslana" and o["wysylka"] == ""
    with pytest.raises(ZlaZmiana):                      # wysłanej nie da się wysłać ponownie
        baza.zgoda(oid, baza.paczka(oid)["wersja"])


def test_zapisuje_dokladnie_wyslany_plik(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    bajty = (cfg.dane_dir / baza.paczka(oid)["pdf"]).read_bytes()
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    kopia = cfg.dane_dir / baza.oferta(oid)["pdf_wyslany"]
    przygotuj(cfg, baza, oid)
    assert kopia.read_bytes() == bajty


def test_zmiana_tresci_uniewaznia_zgode(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    stara = baza.paczka(oid)["wersja"]
    edytuj(cfg, baza, oid, {"temat": "Inny temat"})
    with pytest.raises(ZlaZmiana, match="Treść zmieniła się"):
        baza.zgoda(oid, stara)
    t = baza.zgoda(oid, baza.paczka(oid)["wersja"])
    with pytest.raises(ZlaZmiana):                      # w trakcie wysyłki treść jest zamrożona
        edytuj(cfg, baza, oid, {"temat": "Jeszcze inny"})
    wysylka.wyslij(cfg, baza, t)
    assert len(wyjscia) == 1


def test_podmieniony_plik_nie_wychodzi(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    t = baza.zgoda(oid, baza.paczka(oid)["wersja"])
    (cfg.dane_dir / baza.paczka(oid)["pdf"]).write_bytes(b"%PDF-1.4 inny plik")
    wysylka.wyslij(cfg, baza, t)
    assert wyjscia == [] and baza.oferta(oid)["status"] == "blad"


def test_restart_nie_wznawia_wysylki(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    t = baza.zgoda(oid, baza.paczka(oid)["wersja"])     # zamknięcie aplikacji tuż po kliknięciu
    po = Baza(cfg.baza)
    assert po.po_restarcie() == 1
    o = po.oferta(oid)
    assert o["status"] == "blad" and o["wysylka"] == "" and "Sprawdź na portalu" in po.historia(oid)[-1]["opis"]
    with pytest.raises(ZlaZmiana):
        wysylka.wyslij(cfg, po, t)
    assert wyjscia == []


def test_nie_wysylaj_blokuje_wyslanie(cfg, baza, w_bazie):
    oid = w_bazie()
    baza.status(oid, "nie_wysylaj")
    with pytest.raises(ZlaZmiana):
        baza.zgoda(oid, baza.paczka(oid)["wersja"])


def test_tryb_probny_niczego_nie_wysyla(cfg, baza, w_bazie, wyjscia):
    oid = w_bazie()
    cfg.dry_run = True
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    assert wyjscia == [] and "SYMULACJA" in baza.historia(oid)[-1]["opis"]


@pytest.mark.parametrize("plik", ["config.yaml", "master_cv.yaml"])
def test_dane_przykladowej_osoby_nie_wychodza(cfg, baza, w_bazie, wyjscia, tmp_path, plik):
    """Świeżo sklonowane repozytorium opisuje wymyśloną osobę. Dopóki choć jeden plik jest z przykładu, „Wyślij” niczego nie rusza."""
    oid, klon = w_bazie(), tmp_path / "klon"
    klon.mkdir()
    for n in ("config.example.yaml", "master_cv.example.yaml", ".env.example"):
        shutil.copy(KATALOG / n, klon)
    assert Config(klon).przykladowe_dane and (klon / "config.yaml").exists() and (klon / "master_cv.yaml").exists() and not cfg.przykladowe_dane
    shutil.copy(klon / plik, cfg.katalog / plik)
    cfg.dane = Config(cfg.katalog).dane
    app = utworz(cfg, baza, z_harmonogramem=False)
    with TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Aplikator": app.state.token}) as k:
        r = k.post(f"/api/oferty/{oid}/wyslij", json={"wersja": baza.paczka(oid)["wersja"]})
        assert r.status_code == 409 and "przykładowej osoby" in r.text and k.get("/api/stan").json()["przyklad"] is True
        cfg.dry_run = True
        assert wysylka.przeszkoda(cfg, baza.oferta(oid)) == ""          # w trybie próbnym i tak nic nie wychodzi
    assert not wyjscia and baza.oferta(oid)["status"] == "czeka_na_decyzje" and not baza.wiele("SELECT * FROM zgody")


def test_pytanie_z_formularza_wraca_do_mnie(cfg, baza, w_bazie, monkeypatch):
    oid = w_bazie()
    pyt = [{"klucz": "oczekiwania finansowe", "tresc": "Oczekiwania finansowe", "typ": "tekst", "opcje": [], "wymagane": True}]
    monkeypatch.setattr(wysylka, "wyslij_formularzem", lambda cfg, a, k, pdf, **kw: kw["po_wyniku"](WynikWysylki("pytania", "Formularz pyta", pyt)))
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    assert baza.oferta(oid)["status"] == "czeka_na_decyzje"
    with pytest.raises(ZlaZmiana, match="Odpowiedz najpierw"):
        baza.zgoda(oid, baza.paczka(oid)["wersja"])
    baza.odpowiedz(oid, baza.pytania(oid)[0]["id"], "35 zł/h", True)
    assert baza.zgoda(oid, baza.paczka(oid)["wersja"])


def test_niepewny_wynik_nie_jest_ponawiany(cfg, baza, w_bazie, monkeypatch):
    oid, ile = w_bazie(), []
    monkeypatch.setattr(wysylka, "wyslij_formularzem", lambda *a, **kw: (ile.append(1), kw["po_wyniku"](WynikWysylki("niepewna", "Brak potwierdzenia"))))
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    assert len(ile) == 1 and baza.oferta(oid)["status"] == "blad" and baza.oferta(oid)["pdf_wyslany"]


def test_tylko_przycisk_uruchamia_wysylke():
    """W całym kodzie jest jedno wywołanie wysyłki: w obsłudze przycisku. Szukanie, poczta i harmonogram jej nie importują."""
    uzycia = []
    for p in (KATALOG / "app").rglob("*.py"):
        for w in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(w, ast.Attribute) and w.attr == "wyslij" and isinstance(w.value, ast.Name) and w.value.id == "wysylka":
                uzycia.append(p.name)
            if isinstance(w, (ast.ImportFrom, ast.Import)) and p.name in ("pipeline.py", "harmonogram.py", "monitor.py", "paczka.py", "start.py", "porzadki.py", "autostart.py"):
                nazwy = (getattr(w, "module", "") or "") + " ".join(a.name for a in w.names)
                assert "submit" not in nazwy and "wysylka" not in nazwy, p.name
    assert uzycia == ["serwer.py"]
    assert Path(KATALOG / "app/harmonogram.py").read_text(encoding="utf-8").count("wyslij(") == 0
