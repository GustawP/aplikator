"""Przy każdej ofercie widać, kto napisał tekst: model językowy, automat czy Ty."""
import json

import pytest
from fastapi.testclient import TestClient

from app import autorzy, porzadki
from app.llm import BladLLM
from app.paczka import dopisz_umiejetnosc, edytuj, master, oczysc, przygotuj
from app.web.serwer import utworz

BAZOWY = "http://127.0.0.1:8765"
WIADOMOSC = ("Dzień dobry,\n\naplikuję na staż w Dziale IT. Od kilku lat pomagam w bieżących sprawach informatycznych biura rachunkowego. "
             "W kole naukowym kierowałem projektem chatbota w Pythonie z testami w GitHub Actions. Mogę zacząć od zaraz i pracować do pełnego etatu.")


class Model:
    gotowy, dostawca = True, "gemini"

    def __init__(self, wiadomosc=WIADOMOSC, punkty=None, podsumowanie="", blad=""):
        self.w, self.p, self.s, self.blad = wiadomosc, punkty or {}, podsumowanie, blad

    def json(self, *a, **kw):
        if self.blad:
            raise BladLLM(self.blad)
        return {"podsumowanie": self.s, "punkty": [{"id": k, "tekst": v} for k, v in self.p.items()], "wiadomosc": self.w, "temat": "Aplikacja na staż"}


IT = {"biuro.it": "Bieżące wsparcie IT dla użytkowników biura rachunkowego"}


@pytest.fixture
def paczka(cfg, baza, oferta):
    def zrob(model=None, **kw):
        oid = baza.dodaj(oferta(**kw), "czeka_na_decyzje")
        przygotuj(cfg, baza, oid, model)
        return oid
    return zrob


def skrot(cfg, baza, oid):
    return autorzy.skrot(baza.paczka(oid), master(cfg, baza))


def test_bez_modelu_wszystko_uklada_automat(cfg, baza, paczka):
    s = skrot(cfg, baza, paczka())
    assert (s["wiadomosc"], s["podsumowanie"], s["punkty"]["model"], s["punkty"]["ty"]) == ("automat", "automat", 0, 0) and s["punkty"]["automat"] > 5


def test_podpis_jest_osobno_dla_kazdego_fragmentu(cfg, baza, paczka):
    oid = paczka(Model(punkty=IT))
    s = skrot(cfg, baza, oid)
    assert (s["model"], s["wiadomosc"], s["podsumowanie"], s["punkty"]["model"]) == ("Gemini", "model", "automat", 1)
    edytuj(cfg, baza, oid, {"wiadomosc": "Dzień dobry,\n\nmoja wersja.", "cv:podsumowanie": "Moje podsumowanie."})
    s = skrot(cfg, baza, oid)
    assert (s["wiadomosc"], s["podsumowanie"], s["punkty"]["model"], s["punkty"]["ty"]) == ("ty", "ty", 1, 0)
    dopisz_umiejetnosc(cfg, baza, oid, "PowerShell", "znam")
    assert skrot(cfg, baza, oid)["wiadomosc"] == "ty"


def test_claude_podpisuje_sie_swoja_nazwa(cfg, baza, paczka):
    m = Model()
    m.dostawca = "anthropic"
    assert skrot(cfg, baza, paczka(m))["model"] == "Claude"


def test_odrzucona_wiadomosc_nie_jest_podpisana_modelem(cfg, baza, paczka):
    """Model odpowiedział, ale nic nie przeszło kontroli: to, co widać, napisał automat, i tak ma być podpisane."""
    oid = paczka(Model(wiadomosc="Dzień dobry,\n\naplikuję na staż. Zarządzałem budżetem i szkoliłem pracowników. Usprawniłem procesy biznesowe w korporacji międzynarodowej, zwiększając sprzedaż."))
    s = skrot(cfg, baza, oid)
    assert s["wiadomosc"] == "automat" and s["punkty"]["model"] == 0
    app = utworz(cfg, baza, z_harmonogramem=False)
    with TestClient(app, base_url=BAZOWY) as k:
        a = k.get(f"/api/oferty/{oid}").json()["paczka"]["autorzy"]
        assert "budżetem" in a["odpadlo"] and a["powod"] == ""              # słowa w oryginalnej pisowni
        assert k.get("/api/oferty").json()[0]["autorzy"]["wiadomosc"] == "automat"


def test_widac_dlaczego_model_nie_pisal(cfg, baza, paczka):
    p = baza.paczka(paczka(Model(blad="Model językowy nie odpowiedział poprawnie (HTTP 503)")))
    assert p["autor"] == "reguly" and p["autorzy"]["powod"] == "Gemini tym razem nie odpowiedział, więc tekst ułożył automat. Powód: HTTP 503"


def test_dlugie_teksty_modelu_nie_przepadaja(cfg, baza, paczka):
    """Gdy przez model CV ma dwie strony, znika kilka punktów z końca, a nie praca modelu."""
    from app.pdf import strony
    long = {"biuro.jpk": "Wdrożenie narzędzia na Windows, które poprawia pliki JPK_FA przed importem do programu księgowego, razem z instrukcją dla użytkowniczki i bieżącą pomocą w sprawach informatycznych biura rachunkowego",
            "chatbot.testy": "Automatyzacja 42 testów w GitHub Actions; integracja komponentów ujawniła 6 błędów, których wcześniejsze testy nie wyłapały, więc testy uruchamiają się automatycznie w GitHub Actions"} | IT
    oid = paczka(Model(punkty=long))
    p = baza.paczka(oid)
    assert strony((cfg.dane_dir / p["pdf"]).read_bytes()) == 1 and skrot(cfg, baza, oid)["punkty"]["model"] >= 2


def test_stare_paczki_dostaja_podpis_bez_zmiany_tresci(cfg, baza, paczka):
    a, b = paczka(Model(punkty=IT)), paczka(url="https://www.pracuj.pl/praca/inna,oferta,1002", tytul="Staż w dziale helpdesk", firma="Druga Firma")
    przed = {x: baza.paczka(x) for x in (a, b)}
    with baza.tx() as c:
        c.execute("UPDATE paczki SET autorzy='{}'")
    baza.ustaw("wersja_danych", "3")
    porzadki.przy_starcie(cfg, baza)
    for x in (a, b):
        po = baza.paczka(x)
        assert po["wersja"] == przed[x]["wersja"] and po["cv"] == przed[x]["cv"] and po["utworzono"] == przed[x]["utworzono"]
    assert skrot(cfg, baza, a)["wiadomosc"] == "model" and skrot(cfg, baza, a)["punkty"]["model"] == 1
    assert skrot(cfg, baza, b)["wiadomosc"] == "automat" and baza.wez("wersja_danych") == "9"


def test_czyszczenie_podpisuje_to_co_zostalo(cfg, baza, paczka):
    oid = paczka(Model(punkty=IT))
    p = baza.paczka(oid)
    p["cv"]["podsumowanie"]["tekst"] = "Dynamiczny menedżer z sukcesami w sprzedaży międzynarodowej."
    with baza.tx() as c:
        c.execute("UPDATE paczki SET cv=? WHERE oferta_id=?", (json.dumps(p["cv"], ensure_ascii=False), oid))
    assert oczysc(cfg, baza, oid)
    s = skrot(cfg, baza, oid)
    assert (s["wiadomosc"], s["podsumowanie"], s["punkty"]["model"]) == ("model", "automat", 1)


def test_oferta_ktora_stanela_na_logowaniu_wraca_do_decyzji(cfg, baza, paczka):
    a, b = paczka(), paczka(url="https://www.pracuj.pl/praca/inna,oferta,1003", tytul="Staż w dziale helpdesk", firma="Druga Firma")
    baza.status(a, "blad", "x", powod="Nie udało się otworzyć lub wypełnić formularza (TimeoutError). Sprawdź, czy nic nie poszło, i spróbuj ręcznie")
    baza.status(b, "blad", "x", powod="Formularz został wysłany, ale strona nie pokazała potwierdzenia")
    baza.ustaw("wersja_danych", "3")
    porzadki.przy_starcie(cfg, baza)
    assert baza.oferta(a)["status"] == "czeka_na_decyzje" and baza.oferta(a)["powod"] == ""
    assert baza.oferta(b)["status"] == "blad"                       # tu mogło pójść, więc zostaje do sprawdzenia


def test_oferta_zatrzymana_przez_otwarte_okno_wraca_do_decyzji(cfg, baza, paczka):
    """Przeglądarka aplikacji w ogóle się nie otworzyła, więc nic nie mogło wyjść."""
    a, b = paczka(), paczka(url="https://www.pracuj.pl/praca/inna,oferta,1004", tytul="Staż w dziale helpdesk", firma="Druga Firma")
    baza.status(a, "blad", "x", powod="Nie udało się otworzyć strony z formularzem (BladPobierania). Nic nie zostało wysłane, możesz spróbować jeszcze raz")
    baza.status(b, "blad", "x", powod="Wysyłanie przerwane, sprawdź na portalu, czy zgłoszenie doszło")
    baza.ustaw("wersja_danych", "5")
    porzadki.przy_starcie(cfg, baza)
    assert (baza.oferta(a)["status"], baza.oferta(a)["powod"], baza.oferta(b)["status"]) == ("czeka_na_decyzje", "", "blad")
    baza.status(a, "blad", "x", powod="Nie udało się otworzyć strony z formularzem (BladPobierania). Nic nie zostało wysłane, możesz spróbować jeszcze raz")
    porzadki.przy_starcie(cfg, baza)
    assert baza.oferta(a)["status"] == "blad"                       # tylko raz, przy przejściu na nową wersję


def test_oferta_zatrzymana_przy_sprawdzaniu_wraca_do_decyzji(cfg, baza, paczka):
    """Okno aplikacji stanęło na stronie sprawdzającej. Przy okazji podgląd czekających ofert mówi o zgodach to, co naprawdę zostanie zaznaczone."""
    a = paczka()
    baza.status(a, "do_recznego", "x", powod="Nie rozpoznałem przycisku wysyłającego. Dokończ w otwartym oknie")
    p = baza.paczka(a)
    with baza.tx() as c:
        c.execute("UPDATE paczki SET odpowiedzi=? WHERE oferta_id=?", (json.dumps([{"pytanie": "Zgody dodatkowe (przyszłe rekrutacje, marketing)", "odpowiedz": "nie"}], ensure_ascii=False), a))
    baza.ustaw("wersja_danych", "6")
    porzadki.przy_starcie(cfg, baza)
    n = baza.paczka(a)
    assert (baza.oferta(a)["status"], baza.oferta(a)["powod"]) == ("czeka_na_decyzje", "")
    zgody = {x["pytanie"]: x["odpowiedz"] for x in n["odpowiedzi"] if "gody" in x["pytanie"]}
    assert zgody == {"Zgody na przyszłe rekrutacje i w grupie firmy": "tak", "Zgody marketingowe (newsletter, reklamy)": "nie"}
    assert n["cv"] == p["cv"] and n["wiadomosc"] == p["wiadomosc"] and n["wersja"] == p["wersja"]      # ta sama treść, więc ta sama wersja, co świeżo złożona
