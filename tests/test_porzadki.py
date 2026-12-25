"""Terminy, powtórki i ponowna ocena po zmianie filtrów."""
import sqlite3
from datetime import date

from app import pipeline, porzadki
from app.db import Baza
from app.filtry import ocen
from app.oferta import ta_sama_firma

DZIS = date(2026, 12, 24)
DLUGA = "Nasze wymagania\n" + "\n".join(f"• wymaganie numer{i} dotyczące obszaru{i}" for i in range(30))


def test_ta_sama_firma():
    assert ta_sama_firma("Alfatech", "Alfatech Strategy & Consulting") and ta_sama_firma("PUNKTY", "Program Partnerski Polska Sp. z o.o. (PUNKTY)")
    assert not ta_sama_firma("SIGMA TAU sp. z o.o.", "Omega") and not ta_sama_firma("Bank Alfa S.A.", "Bank Beta S.A.")


def test_powtorka_pod_inna_nazwa_firmy(cfg, baza, oferta):
    a = baza.dodaj(oferta(tytul="Staż w dziale Analityki", firma="Program Partnerski Polska Sp. z o.o. (PUNKTY)", tresc=DLUGA), "czeka_na_decyzje")
    w = {"znane": 0}
    b = oferta(url="https://justjoin.it/job-offer/punkty-staz", zrodlo="justjoin", tytul="Staż w dziale Analityki", firma="PUNKTY", tresc=DLUGA)
    assert pipeline._powtorka(baza, b, w) and [x["zrodlo"] for x in baza.wiele("SELECT * FROM linki WHERE oferta_id=?", a)] == ["justjoin"]
    inna = oferta(url="https://justjoin.it/job-offer/inna", tytul="Staż w dziale Analityki", firma="Omega", tresc=DLUGA.replace("wymaganie", "zadanie").replace("obszaru", "tematu").replace("numer", "nr"))
    assert not pipeline._powtorka(baza, inna, w)


def test_laczenie_starych_powtorek(cfg, baza, oferta):
    a = baza.dodaj(oferta(url="https://justjoin.it/job-offer/a", zrodlo="justjoin", tytul="Internship Program", firma="Alfatech", tresc=DLUGA, aplikuj={"rodzaj": "strona", "adres": "https://a.pl"}), "czeka_na_decyzje")
    b = baza.dodaj(oferta(tytul="Internship Program (He/She/They)", firma="Alfatech Strategy & Consulting", tresc=DLUGA), "czeka_na_decyzje")
    assert porzadki.polacz_powtorki(baza) == 1 and porzadki.polacz_powtorki(baza) == 0
    assert baza.oferta(b)["status"] == "czeka_na_decyzje" and baza.oferta(a)["status"] == "odfiltrowana"       # zostaje ta, którą aplikacja wyśle sama
    assert "Pracuj.pl" in baza.oferta(a)["powod"]


def test_oferta_na_ktora_juz_aplikowalem_znika_z_listy(cfg, baza, oferta):
    baza.dodaj(oferta(url="https://poczta.lokalnie/punkty/staz", zrodlo="poczta", tytul="Staż w dziale Analityki", firma="PUNKTY", tresc=""), "dostarczona")
    a = baza.dodaj(oferta(tytul="Staż w dziale Analityki", firma="Program Partnerski Polska (PUNKTY)", tresc=DLUGA), "czeka_na_decyzje")
    porzadki.polacz_powtorki(baza)
    assert baza.oferta(a)["status"] == "odfiltrowana" and "już aplikowałeś" in baza.oferta(a)["powod"]


def test_wygasle_schodza_z_listy_a_nowy_nabor_wraca(cfg, baza, oferta):
    stara = baza.dodaj(oferta(wygasa="2026-12-23T22:59:59Z"), "czeka_na_decyzje")
    dzisiejsza = baza.dodaj(oferta(url="https://www.pracuj.pl/praca/x,oferta,2", portal_id="2", tytul="Staż Helpdesk", wygasa="2026-12-24T22:59:59Z"), "czeka_na_decyzje")
    wyslana = baza.dodaj(oferta(url="https://www.pracuj.pl/praca/x,oferta,3", portal_id="3", tytul="Staż SQL", wygasa="2026-12-01"), "wyslana")
    assert porzadki.wygasle(baza, DZIS) == 1
    assert baza.oferta(stara)["status"] == "odfiltrowana" and "23.12.2026" in baza.oferta(stara)["powod"]
    assert baza.oferta(dzisiejsza)["status"] == "czeka_na_decyzje" and baza.oferta(wyslana)["status"] == "wyslana"
    assert not pipeline._powtorka(baza, oferta(url="https://www.pracuj.pl/praca/x,oferta,4", portal_id="4", wygasa="2027-01-30"), {"znane": 0})
    baza.status(stara, "czeka_na_decyzje", porzadki.PRZYWROCONA)
    assert porzadki.wygasle(baza, DZIS) == 0            # przywróconej przez Ciebie nie ruszamy


def test_zmiana_filtrow_przelicza_odfiltrowane(cfg, baza, oferta):
    o = oferta(tytul="Stażysta w dziale marketingu", tresc=DLUGA)
    a = baza.dodaj(o, "odfiltrowana", powod=ocen(o, cfg, DZIS).powod)
    bez_tresci = oferta(url="https://rocketjobs.pl/oferta-pracy/b", zrodlo="rocketjobs", tytul="Praktyki w dziale marketingu", tresc="")
    b = baza.dodaj(bez_tresci, "odfiltrowana", powod="Poza Twoimi branżami")
    assert porzadki.przelicz_odfiltrowane(cfg, baza, DZIS) == 0 and baza.oferta(a)["status"] == "odfiltrowana"
    cfg._ustaw("filtry.zawsze_przepusc", ["marketing"])
    assert porzadki.przelicz_odfiltrowane(cfg, baza, DZIS) == 1
    assert baza.oferta(a)["status"] == "czeka_na_decyzje" and baza.oferta(a)["punkty"] > 0
    assert baza.oferta(b) is None                       # bez treści: następne szukanie wczyta ją od nowa
    assert porzadki.przelicz_odfiltrowane(cfg, baza, DZIS) == 0


def test_przypomnienie_raz_dziennie(cfg, baza, oferta, monkeypatch):
    t = []
    monkeypatch.setattr("app.powiadomienia.powiadom", lambda c, x: t.append(x))
    baza.dodaj(oferta(wygasa="2026-12-24T22:59:59Z"), "czeka_na_decyzje")
    baza.dodaj(oferta(url="https://x.pl/2", tytul="Staż późniejszy", wygasa="2027-01-10"), "czeka_na_decyzje")
    assert porzadki.przypomnij_o_terminach(cfg, baza, DZIS) == 1 and porzadki.przypomnij_o_terminach(cfg, baza, DZIS) == 0
    assert len(t) == 1 and "dziś: Stażysta w Dziale IT" in t[0] and "późniejszy" not in t[0]


def test_baza_z_wersji_1_0(tmp_path, cfg, baza, oferta):
    """Starsza baza nie ma nowych kolumn. Dostaje je bez utraty danych."""
    baza.dodaj(oferta(), "wyslana")
    c = sqlite3.connect(cfg.baza)
    c.executescript("DROP INDEX i_oferty_tytul; ALTER TABLE oferty DROP COLUMN klucz_tytulu; ALTER TABLE oferty DROP COLUMN kategoria_portalu;")
    c.close()
    nowa = Baza(cfg.baza)
    assert nowa.oferta(1)["status"] == "wyslana" and nowa.znajdz_to_samo(oferta(url="https://inny.pl/1", firma="Przykład"))["id"] == 1


def test_powtorka_z_dopiskiem_w_tytule(cfg, baza, oferta):
    a = baza.dodaj(oferta(tytul="Python Backend Developer", firma="Fundacja Nauka Zdalna", tresc=DLUGA), "czeka_na_decyzje")
    b = oferta(url="https://justjoin.it/job-offer/x", zrodlo="justjoin", tytul="Python Backend Developer (Junior +)", firma="Fundacja Nauka Zdalna", tresc=DLUGA)
    assert baza.znajdz_to_samo(b)["id"] == a
    b2 = baza.dodaj(b, "czeka_na_decyzje")
    inna = baza.dodaj(oferta(url="https://justjoin.it/job-offer/y", tytul="Frontend Developer", firma="Fundacja Nauka Zdalna", tresc=DLUGA), "czeka_na_decyzje")
    ten_sam_portal = baza.dodaj(oferta(url="https://www.pracuj.pl/praca/z,oferta,9", portal_id="9", tytul="Python Backend Developer (LLM)", firma="Fundacja Nauka Zdalna", tresc=DLUGA), "czeka_na_decyzje")
    assert porzadki.polacz_powtorki(baza) == 1 and baza.oferta(b2)["status"] == "odfiltrowana"
    assert baza.oferta(inna)["status"] == baza.oferta(ten_sam_portal)["status"] == "czeka_na_decyzje"      # dwa nabory na jednym portalu to dwie oferty
