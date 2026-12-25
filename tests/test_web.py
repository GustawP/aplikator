import time

import pytest
from fastapi.testclient import TestClient

from app.web.serwer import utworz

BAZOWY = "http://127.0.0.1:8765"


@pytest.fixture
def klient(cfg, baza):
    app = utworz(cfg, baza, z_harmonogramem=False)
    with TestClient(app, base_url=BAZOWY) as k:
        k.headers["X-Aplikator"] = app.state.token
        yield k


def czekaj(k, oid):
    for _ in range(60):
        d = k.get(f"/api/oferty/{oid}").json()
        if not d["oferta"]["wysylka"]:
            return d
        time.sleep(0.05)
    raise AssertionError("wysyłka się nie skończyła")


def test_obce_strony_nie_maja_dostepu(cfg, baza, w_bazie):
    oid = w_bazie()
    app = utworz(cfg, baza, z_harmonogramem=False)
    with TestClient(app, base_url=BAZOWY) as k:
        w = baza.paczka(oid)["wersja"]
        assert k.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w}).status_code == 403                                      # bez tokenu strony
        assert k.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w}, headers={"X-Aplikator": "zly"}).status_code == 403
        assert k.get("/api/stan", headers={"Host": "zla.strona"}).status_code == 403                                          # DNS rebinding
        assert k.get("/api/stan").status_code == 200
    assert baza.oferta(oid)["status"] == "czeka_na_decyzje"


def test_lista_i_szczegoly(klient, w_bazie):
    oid = w_bazie()
    [o] = klient.get("/api/oferty?status=czeka_na_decyzje").json()
    assert o["portal"] == "Pracuj.pl" and "tresc" not in o
    d = klient.get(f"/api/oferty/{oid}").json()
    assert d["oferta"]["sekcje"]["wymaga"] and d["paczka"]["wersja"] and d["paczka"]["braki"] and d["oferta"]["sposob"]["tryb"] == "przegladarka" and d["paczka"]["sciezka_pdf"].endswith(".pdf")
    assert klient.get(f"/api/oferty/{oid}/cv.pdf").content.startswith(b"%PDF")


def test_wyslij_w_trybie_probnym(cfg, klient, w_bazie):
    oid = w_bazie()
    cfg.dry_run = True
    w = klient.get(f"/api/oferty/{oid}").json()["paczka"]["wersja"]
    assert klient.post(f"/api/oferty/{oid}/wyslij", json={"wersja": "0" * 32}).status_code == 409                             # nieaktualny podgląd
    assert klient.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w}).status_code == 200
    d = czekaj(klient, oid)
    assert d["oferta"]["status"] == "wyslana" and "SYMULACJA" in d["historia"][-1]["opis"]
    assert klient.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w}).status_code == 409                                    # drugie kliknięcie
    assert klient.get(f"/api/oferty/{oid}/wyslane.pdf").content.startswith(b"%PDF")


def test_nie_wysylaj_i_przywroc(klient, baza, w_bazie):
    oid = w_bazie()
    assert klient.post(f"/api/oferty/{oid}/nie-wysylaj", json={}).status_code == 200
    assert klient.get("/api/oferty").json() == [] and baza.oferta(oid)["status"] == "nie_wysylaj"
    assert klient.post(f"/api/oferty/{oid}/przywroc", json={}).status_code == 200
    assert len(klient.get("/api/oferty").json()) == 1


def test_edycja_i_znam_to(klient, w_bazie):
    oid = w_bazie()
    d = klient.post(f"/api/oferty/{oid}/edytuj", json={"zmiany": {"cv:biuro.it": "Administracja klastrami Kubernetes w biurze"}}).json()
    h = [f["html"] for s in d["paczka"]["sekcje"] for p in s["pozycje"] for f in p["punkty"] if f["src"] == "biuro.it"][0]
    assert "<mark>klastrami Kubernetes</mark>" in h
    d = klient.post("/api/umiejetnosci", json={"nazwa": "Active Directory", "stan": "znam", "oferta_id": oid}).json()
    assert "Active Directory" not in d["paczka"]["braki"]
    assert any("Active Directory" in f["tekst"] for s in d["paczka"]["sekcje"] for p in s["pozycje"] for f in p["punkty"])
    assert klient.post(f"/api/oferty/{oid}/edytuj", json={"zmiany": {"cv:nie.ma": "x"}}).status_code == 400


def test_znam_to_nie_kasuje_moich_poprawek(klient, w_bazie):
    oid = w_bazie()
    klient.post(f"/api/oferty/{oid}/edytuj", json={"zmiany": {"cv:biuro.it": "Moja własna wersja punktu", "wiadomosc": "Dzień dobry,\n\nmoja wiadomość.\n\nPozdrawiam"}})
    d = klient.post("/api/umiejetnosci", json={"nazwa": "PowerShell", "stan": "znam", "oferta_id": oid}).json()
    d = klient.post("/api/umiejetnosci", json={"nazwa": "Active Directory", "stan": "ucze_sie", "oferta_id": oid}).json()
    t = [f["tekst"] for s in d["paczka"]["sekcje"] for p in s["pozycje"] for f in p["punkty"]]
    assert "Moja własna wersja punktu" in t and "PowerShell" in t
    w = d["paczka"]["wiadomosc"]
    assert "moja wiadomość." in w and "nie znam jeszcze: Active Directory" in w and w.endswith("Pozdrawiam")


def test_tresc_ogloszenia_nie_jest_kodem(klient, w_bazie):
    oid = w_bazie(tytul="Staż IT <img src=x onerror=alert(1)>")
    d = klient.get(f"/api/oferty/{oid}").json()
    assert "<img" not in "".join(f["html"] for s in d["paczka"]["sekcje"] for p in s["pozycje"] for f in p["punkty"])
    assert "script-src" not in klient.get("/").headers["content-security-policy"] and "default-src 'self'" in klient.get("/").headers["content-security-policy"]


def test_poczta_i_stan_bez_kluczy(klient):
    s = klient.get("/api/stan").json()
    assert s["poczta"]["gotowa"] is False and s["llm"]["gotowy"] is False and s["smtp"] is False
    assert klient.post("/api/poczta", json={}).status_code == 409


def test_polaczenia_mowia_czego_brakuje(cfg, klient, monkeypatch):
    s = klient.get("/api/stan").json()
    assert s["powiadomienia"] == [] and s["jooble"] is False and s["llm"]["gotowy"] is False and s["poczta"]["gotowa"] is False
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:TAJNE")                    # bez TELEGRAM_CHAT_ID to jeszcze nie komplet
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://discord.com/api/webhooks/TAJNE")
    monkeypatch.setenv("JOOBLE_KLUCZ", "TAJNE")
    r = klient.get("/api/stan")
    assert r.json()["powiadomienia"] == ["Discord"] and r.json()["jooble"] is True and "TAJNE" not in r.text
    monkeypatch.setenv("LLM_KLUCZ", "AQ.TAJNE")                          # sam klucz wystarczy, dostawcę zdradza początek
    r = klient.get("/api/stan")
    assert r.json()["llm"] == {"gotowy": True, "model": "gemini-3.8-flash", "uwaga": "", "blad": ""} and "TAJNE" not in r.text
    monkeypatch.setenv("LLM_DOSTAWCA", "mistral")
    assert "mistral" in klient.get("/api/stan").json()["llm"]["blad"]


def test_przepisywanie_cv_z_przycisku(cfg, baza, klient, oferta, monkeypatch):
    from app import pipeline
    from app.paczka import przygotuj
    oid = baza.dodaj(oferta(), "czeka_na_decyzje")
    przygotuj(cfg, baza, oid)
    assert klient.get("/api/stan").json()["do_przepisania"] == 1
    assert klient.post("/api/przepisz", json={}).status_code == 409                                  # bez klucza
    monkeypatch.setenv("LLM_KLUCZ", "AQ.x")
    zlecone = []
    monkeypatch.setattr(pipeline, "przepisz_cv", lambda c, b: zlecone.append(1))
    assert klient.post("/api/przepisz", json={}, headers={"x-aplikator": "zly"}).status_code == 403 and not zlecone
    assert klient.post("/api/przepisz", json={}).status_code == 200
    monkeypatch.setitem(pipeline.POSTEP, "trwa", True)
    monkeypatch.setitem(pipeline.POSTEP, "rodzaj", "cv")
    assert klient.post("/api/przepisz", json={}).status_code == 409 and "przepisywać" in klient.post("/api/szukaj", json={}).json()["blad"]
    assert klient.post("/api/przepisz/zatrzymaj", json={}).status_code == 200 and pipeline.DOSC.is_set()


def test_motyw_wczytuje_sie_przed_stylami(klient):
    html = klient.get("/").text
    assert html.index("/static/motyw.js") < html.index("/static/styl.css") and "ciemny" in klient.get("/static/motyw.js").text


def test_wyslij_przy_otwartym_oknie_od_razu_mowi_co_zamknac(cfg, baza, klient, w_bazie, monkeypatch):
    """Odmowa przychodzi w odpowiedzi na kliknięcie: bez zużytej zgody i bez zmiany statusu. Dotyczy tylko formularzy wysyłanych w oknie aplikacji."""
    from app.submit import formularz, wysylka
    oid, wysylki = w_bazie(aplikuj={"rodzaj": "erecruiter", "adres": "https://system.erecruiter.pl/x"}), []
    monkeypatch.setattr(wysylka, "wyslij", lambda c, b, t: wysylki.append(t))
    w = baza.paczka(oid)["wersja"]
    monkeypatch.setattr(formularz, "profil_zajety", lambda c: True)          # okno zostało po poprzednim uruchomieniu, więc OKNO nic o nim nie wie
    assert klient.get("/api/stan").json()["okno"] == "otwarte"
    r = klient.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w})
    assert r.status_code == 409 and "Nic nie zostało wysłane" in r.json()["blad"] and "ze wszystkimi kartami" in r.json()["blad"]
    o = baza.oferta(oid)
    assert (o["status"], o["wysylka"], wysylki) == ("czeka_na_decyzje", "", []) and not baza.wiele("SELECT * FROM zgody")
    for a in ({"rodzaj": "email", "adres": "praca@firma.pl"}, {"rodzaj": "pracuj", "adres": "https://www.pracuj.pl/aplikuj/x,oferta,1005238447"}, {"rodzaj": "strona", "adres": "https://firma.pl/kariera"}):
        baza.zapisz_pola(oid, aplikuj=a)
        assert wysylka.przeszkoda(cfg, baza.oferta(oid)) == ""               # poczta i Twoja przeglądarka okna aplikacji nie potrzebują
    baza.zapisz_pola(oid, aplikuj={"rodzaj": "erecruiter", "adres": "https://system.erecruiter.pl/x"})
    monkeypatch.setattr(formularz, "profil_zajety", lambda c: False)
    assert klient.post(f"/api/oferty/{oid}/wyslij", json={"wersja": w}).status_code == 200


def test_strona_wie_ze_w_folderze_jest_nowsza_wersja(klient, monkeypatch):
    from app import __version__
    from app.web import serwer
    assert klient.get("/api/stan").json()["wersja"] == {"dziala": __version__, "w_folderze": __version__}
    monkeypatch.setattr(serwer, "_wersja_w_folderze", lambda: "9.9.9")
    assert klient.get("/api/stan").json()["wersja"]["w_folderze"] == "9.9.9"
