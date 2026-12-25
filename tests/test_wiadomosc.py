"""Wiadomość na Pracuj.pl ma limit 500 znaków. Skracana ma być z sensem, a nie ucinana."""
import pytest

from app import wiadomosc as w
from app.config import KATALOG
from app.mastercv import MasterCV
from app.paczka import odswiez_formularze, dopisz_umiejetnosc, edytuj, przygotuj, sprawdz_pdf


@pytest.fixture(scope="module")
def m():
    return MasterCV(KATALOG / "master_cv.example.yaml")


@pytest.mark.parametrize("tytul", ["Staż IT", "Młodszy Specjalista / Młodsza Specjalistka ds. Bezpieczeństwa IT (Zespół Monitorowania Bezpieczeństwa)", "Bardzo długa nazwa stanowiska " * 8])
def test_automat_miesci_sie_w_limicie(m, oferta, tytul):
    for j in ("pl", "en"):
        for kat in [*m.d["atuty"], "inne", "it"]:
            t = w.napisz(oferta(tytul=tytul), m, j, kat, w.LIMIT_PRACUJ)
            assert w.dlugosc(t) <= 500 and w.z_szablonu(t, m) and t.endswith("Jan Przykładowy") and ("od zaraz" in t or "immediately" in t), (j, kat, len(t))
    assert w.dlugosc(w.napisz(oferta(), m, "pl", "it")) > 500                # bez limitu zostaje pełna wersja


def test_skracanie_wiadomosci_modelu():
    t = ("Dzień dobry,\n\naplikuję na stanowisko „Jr. Developer”. Pierwszy powód jest konkretny i wystarczająco długi, żeby zająć miejsce w wiadomości. "
         + "Drugi powód też jest długi i zajmuje sporo miejsca, bo opowiada o projekcie z testami. " * 4 + "Jestem dostępny od zaraz.\n\nPozdrawiam\nJan Przykładowy\n+48 000 000 000")
    k = w.zmiesc(t, 500)
    assert w.dlugosc(k) <= 500 and k.startswith("Dzień dobry,\n\naplikuję na stanowisko „Jr. Developer”. Pierwszy powód") and k.endswith("Jestem dostępny od zaraz.\n\nPozdrawiam\nJan Przykładowy")
    assert w.zmiesc(t, 0) == t and w.zmiesc("krótka", 500) == "krótka"


def test_podglad_i_edycja_pilnuja_limitu(cfg, baza, w_bazie):
    oid = w_bazie()                                                           # oferta z Pracuj.pl
    p = baza.paczka(oid)
    assert w.dlugosc(p["wiadomosc"]) <= 500 and next(x["odpowiedz"] for x in p["odpowiedzi"] if x["pytanie"] == "E-mail") == "adres Twojego konta na Pracuj.pl"
    with pytest.raises(ValueError, match="do 500 znaków, a ta ma 600"):
        edytuj(cfg, baza, oid, {"wiadomosc": "x" * 600})
    baza.ustaw_umiejetnosc("PowerShell", "ucze_sie")
    dopisz_umiejetnosc(cfg, baza, oid, "PowerShell", "ucze_sie")
    t = baza.paczka(oid)["wiadomosc"]
    assert "nie znam jeszcze: PowerShell" in t and w.dlugosc(t) <= 500
    inna = w_bazie(url="https://rocketjobs.pl/x", aplikuj={"rodzaj": "strona", "adres": "https://x.pl"}, tytul="Staż w dziale helpdesk", firma="Druga Firma", zrodlo="rocketjobs")
    assert w.dlugosc(baza.paczka(inna)["wiadomosc"]) > 500 and "jan.przykladowy@" in str(baza.paczka(inna)["odpowiedzi"])


def test_stare_paczki_dostosowuja_sie_do_formularza(cfg, baza, w_bazie, monkeypatch):
    monkeypatch.setattr(w, "LIMIT_PRACUJ", 0)
    monkeypatch.setattr("app.paczka.dane_formularza", lambda c, r="": [{"pytanie": "E-mail", "odpowiedz": "stary"}])
    a, b = w_bazie(), w_bazie(url="https://www.pracuj.pl/praca/inna,oferta,1002", tytul="Staż w dziale helpdesk", firma="Druga Firma")
    edytuj(cfg, baza, b, {"wiadomosc": "Moja długa wiadomość. " * 40})
    przed = {x: baza.paczka(x) for x in (a, b)}
    monkeypatch.undo()
    assert odswiez_formularze(cfg, baza) == 2
    pa, pb = baza.paczka(a), baza.paczka(b)
    assert w.dlugosc(przed[a]["wiadomosc"]) > 500 >= w.dlugosc(pa["wiadomosc"]) and pa["cv"] == przed[a]["cv"] and sprawdz_pdf(cfg, pa) and pa["wersja"] != przed[a]["wersja"]
    assert pb["wiadomosc"] == przed[b]["wiadomosc"] and pb["autor"] == "edycja"      # Twojego tekstu nie rusza, zatrzyma go dopiero wysyłka
    assert odswiez_formularze(cfg, baza) == 0
