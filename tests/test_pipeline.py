import json

import httpx
import pytest

from app import pipeline
from app.config import KATALOG
from app.pobieranie import BladPobierania, Pobieracz, PotrzebnaInterwencja, wyglada_na_captcha
from app.sources.baza import Zrodlo, zarejestrowane


@pytest.fixture
def zrodla(monkeypatch, cfg):
    """Podstawia własne źródła zamiast prawdziwych portali."""
    def ustaw(**klasy):
        monkeypatch.setattr(pipeline, "wszystkie", lambda: klasy)
        for k in klasy:
            cfg._ustaw(f"zrodla.{k}", {"wlaczone": True})
    przed = dict(zarejestrowane)
    yield ustaw
    zarejestrowane.clear()
    zarejestrowane.update(przed)


def zrodlo(nazwa_, oferty=(), blad=None, blad_szczegolow=()):
    class Z(Zrodlo):
        nazwa = nazwa_

        def lista(self):
            if blad:
                raise blad
            yield from oferty

        def szczegoly(self, o):
            if o.url in blad_szczegolow:
                raise BladPobierania("strona nie działa")
            o.ma_szczegoly = True
            return o
    Z.klucz = nazwa_.lower()
    return Z


def test_awaria_portalu_nie_zatrzymuje_reszty(cfg, baza, oferta, zrodla):
    zrodla(a=zrodlo("A", blad=RuntimeError("portal padł")), b=zrodlo("B", blad=PotrzebnaInterwencja("B prosi o potwierdzenie", "https://b.pl")),
           c=zrodlo("C", [oferta(), oferta(url="https://c.pl/2", tytul="Staż QA Tester", ma_szczegoly=False)], blad_szczegolow={"https://c.pl/2"}))
    w = pipeline.szukaj(cfg, baza)
    assert w["nowe"] == 1 and "portal padł" in w["bledy"][0] and w["interwencje"][0]["adres"] == "https://b.pl" and "strona nie działa" in w["zrodla"]["C"]["uwagi"][0]
    assert baza.paczka(1)["wersja"] and baza.oferta(1)["status"] == "czeka_na_decyzje"      # CV gotowe, nic nie wysłane


def test_ta_sama_oferta_z_kilku_portali_jest_jedna(cfg, baza, oferta, zrodla):
    zrodla(a=zrodlo("A", [oferta()]), b=zrodlo("B", [oferta(url="https://www.linkedin.com/jobs/view/123456789", zrodlo="linkedin", firma="PRZYKŁAD", tytul="Stażystka/Stażysta w dziale IT (Service Desk) (k/m)")]))
    w = pipeline.szukaj(cfg, baza)
    assert w["nowe"] == 1 and w["znane"] == 1 and [l["zrodlo"] for l in baza.wiele("SELECT * FROM linki")] == ["linkedin"]
    assert pipeline.szukaj(cfg, baza)["nowe"] == 0


@pytest.mark.parametrize("status", ["nie_wysylaj", "wyslana", "odmowa"])
def test_nie_proponuje_ponownie(cfg, baza, oferta, zrodla, status):
    oid = baza.dodaj(oferta(), status)
    zrodla(a=zrodlo("A", [oferta(), oferta(url="https://www.pracuj.pl/praca/ponownie,oferta,2002", portal_id="2002")]))
    assert pipeline.szukaj(cfg, baza)["nowe"] == 0 and baza.oferta(oid)["status"] == status and baza.liczniki()["czeka_na_decyzje"] == 0


def test_odfiltrowana_ma_powod(cfg, baza, oferta, zrodla):
    zrodla(a=zrodlo("A", [oferta(tytul="Kierowca", umowa=["umowa zlecenie"], poziom=[])]))
    pipeline.szukaj(cfg, baza)
    o = baza.oferta(1)
    assert o["status"] == "odfiltrowana" and "kierowca" in o["powod"]


def test_powiadomienie_o_nowych(cfg, baza, oferta, zrodla, monkeypatch):
    t = []
    monkeypatch.setattr(pipeline, "powiadom", lambda c, x: t.append(x))
    zrodla(a=zrodlo("A", [oferta()]))
    pipeline.szukaj(cfg, baza, z_cv=False)
    assert len(t) == 1 and t[0].startswith("1 nowa oferta czeka") and "Service Desk" in t[0]
    pipeline.szukaj(cfg, baza, z_cv=False)
    assert len(t) == 1


def test_ponowienia_i_captcha(cfg, monkeypatch):
    monkeypatch.setattr("app.pobieranie.time.sleep", lambda s: None)
    ile = []

    def odp(r):
        ile.append(r.url.path)
        if r.url.path == "/raz":
            return httpx.Response(500 if len(ile) < 3 else 200, text="ok")
        return httpx.Response(200, text="<title>Just a moment...</title>")
    p = Pobieracz(cfg, httpx.Client(transport=httpx.MockTransport(odp)), bez_przerw=True)
    assert p.tekst("https://x.pl/raz", przegladarka="nie") == "ok" and len(ile) == 3
    with pytest.raises(BladPobierania):
        p.tekst("https://x.pl/captcha", przegladarka="nie")
    assert wyglada_na_captcha("<title>Just a moment...</title>") and not wyglada_na_captcha("<title>Oferty pracy</title>" + "x" * 20000 + "captcha")


def test_przykladowe_ogloszenia_tylko_w_trybie_probnym(cfg, baza, monkeypatch):
    """Świeżo sklonowane repozytorium: w trybie próbnym jest co obejrzeć, a w zwykłym lista czeka na prawdziwe oferty."""
    import shutil
    from datetime import date, timedelta

    from app.start import wczytaj
    (cfg.katalog / "start").mkdir()
    shutil.copy(KATALOG / "start" / "oferty.example.json", cfg.katalog / "start")
    assert wczytaj(cfg, baza) == 0 and not baza.wiele("SELECT id FROM oferty")
    cfg.dry_run, dzis = True, date.today()
    assert wczytaj(cfg, baza) == 9
    w = baza.wiele("SELECT * FROM oferty")
    assert len(w) == 11 and all(dzis.isoformat() < r["wygasa"] <= (dzis + timedelta(days=30)).isoformat() and "example.com" in r["adres"] for r in w)
    assert {r["zrodlo"] for r in w} >= {"pracuj", "rocketjobs", "olx", "firmy"} and all(r["powod"] for r in w if r["status"] == "odfiltrowana")
    # pokaz sam nie zagląda na portale, a z własnymi danymi tryb próbny szuka jak zwykle
    from fastapi.testclient import TestClient

    from app.web.serwer import utworz
    monkeypatch.setattr("app.web.serwer.Harmonogram.start", lambda s: None)
    for przyklad in (True, False):
        cfg.dane["dane"]["przyklad"] = przyklad
        with TestClient(utworz(cfg, baza), base_url=f"http://127.0.0.1:{cfg.port}") as k:
            assert bool(k.get("/api/stan").json()["nastepne"]) is not przyklad


def test_lista_startowa(cfg, baza):
    from datetime import date

    from app.start import wczytaj
    (cfg.katalog / "start").mkdir()
    d = json.loads((KATALOG / "start" / "oferty.example.json").read_text(encoding="utf-8"))["oferty"][:6]
    (cfg.katalog / "start" / "oferty.json").write_text(json.dumps({"oferty": d}, ensure_ascii=False), encoding="utf-8")
    n = wczytaj(cfg, baza, dzis=date.today())
    assert n == 6 and wczytaj(cfg, baza) == 0 and not baza.wiele("SELECT * FROM paczki")
    # przerwane przygotowywanie: następne uruchomienie dokłada tylko brakujące CV i nie rusza Twoich poprawek
    from app.paczka import edytuj, przygotuj, przygotuj_brakujace
    oid = baza.jeden("SELECT id FROM oferty WHERE status='czeka_na_decyzje' LIMIT 1")["id"]
    przygotuj(cfg, baza, oid)
    w = edytuj(cfg, baza, oid, {"wiadomosc": "Moja wersja"})["wersja"]
    assert przygotuj_brakujace(cfg, baza) == n - 1 and len(baza.wiele("SELECT * FROM paczki")) == n
    assert baza.paczka(oid)["wersja"] == w and przygotuj(cfg, baza, oid, nadpisz=False)["wersja"] == w


def test_model_porzadkuje_ale_nie_dopisuje(cfg, oferta):
    from app.analiza import uporzadkuj
    from app.filtry import ocen

    class L:
        gotowy, dostawca = True, "gemini"
        def json(self, *a, **k):
            return {"wymaga": ["Znajomość Active Directory", "Certyfikat CISCO i 5 lat doświadczenia"], "mile_widziane": [], "obowiazki": [], "godziny": "40 godzin", "dyspozycyjnosc": "", "start": "", "okres": "",
                    "oferuje": ["Płatny staż"], "po_stazu": "", "punkty": 90, "pasuje": False, "powod": "Nie pasuje", "cytat": "tego zdania nie ma w ogłoszeniu", "ryzyka": []}
    o = oferta(tresc="Nasze wymagania\n• Znajomość Active Directory\n• Podstawowa znajomość systemów Windows w codziennej pracy z użytkownikami\nTo oferujemy\n• Płatny staż", sekcje={"wymaga": [], "mile_widziane": [], "oczekuje": [], "oferuje": []})
    w = uporzadkuj(o, ocen(oferta(), cfg), L())
    assert o.sekcje["wymaga"] == ["Znajomość Active Directory"] and "godziny" not in o.fakty and w.przeszla     # zmyślony cytat nie odrzuca oferty


def test_alerty_z_poczty_najnowsze_najpierw(cfg, baza, oferta, zrodla, monkeypatch):
    from datetime import datetime, timedelta
    dni = lambda n: (datetime.now() - timedelta(days=n)).isoformat(timespec="seconds")
    P = "https://www.pracuj.pl/praca/"
    with baza.tx() as c:
        c.executemany("INSERT INTO alerty(url, tytul, firma, czas) VALUES(?,?,?,?)", [
            (P + "stare,oferta,1", "Staż stary", "", dni(40)), (P + "a,oferta,2?sendid=x", "Specjalista ds. danych", "", dni(1)),
            (P + "b,oferta,3?sendid=1", "Staż Data", "", dni(3)), (P + "b,oferta,3?sendid=2", "Staż Data", "", dni(2)), (P + "c,oferta,4", "Staż QA", "", dni(1))])
    a = pipeline._alerty(cfg, baza)
    assert [x[1] for x in a] == ["Staż QA", "Staż Data", "Specjalista ds. danych"]         # staże, od najnowszych, bez powtórek i starych
    from app.sources.inne import AlertyMail
    zrodla(alerty_mail=AlertyMail)
    monkeypatch.setattr(AlertyMail, "szczegoly", lambda self, o: oferta(url=o.url, portal_id=o.url[-1], tytul=o.tytul, firma="F" + o.url[-1]))
    cfg._ustaw("szukanie.limit_szczegolow", 2)
    assert pipeline.szukaj(cfg, baza, z_cv=False)["nowe"] == 2
    assert [r["tytul"] for r in baza.wiele("SELECT * FROM alerty WHERE wczytany=0")] == ["Specjalista ds. danych"]      # na ten zabrakło limitu
    assert pipeline.szukaj(cfg, baza, z_cv=False)["zrodla"]["Alerty e-mail"]["znalezione"] == 1


def test_portal_ogranicza_zapytania(cfg, baza, oferta, zrodla):
    ile = []

    class Z(zrodlo("L", [oferta(url=f"https://l.pl/{i}", portal_id=str(i), tytul=f"Staż Data {i}", ma_szczegoly=False) for i in range(5)])):
        def szczegoly(self, o):
            ile.append(o.url)
            raise BladPobierania("www.linkedin.com nie odpowiada (HTTP 429)")
    zrodla(l=Z)
    w = pipeline.szukaj(cfg, baza)
    assert len(ile) == 1 and "ogranicza liczbę zapytań" in w["zrodla"]["L"]["uwagi"][0] and not w["bledy"]


# --- przepisanie czekających CV przez model ---
class Redaktor:
    """Udaje model: przepisuje podsumowanie albo zgłasza błąd."""
    modele, dostawca = ("gemini-3.8-flash",), "gemini"

    def __init__(self, blad="", stoi="", w_trakcie=None):
        self.gotowy, self.blad, self._stoi, self.w_trakcie, self.tytuly = True, blad, stoi, w_trakcie, []

    def json(self, system, tresc, schemat, prosty=False):
        from app.llm import BladLLM
        self.tytuly.append(tresc.split("\n")[0].removeprefix("Stanowisko: "))
        if self.w_trakcie:
            self.w_trakcie()
        if self.blad:
            raise BladLLM(self.blad)
        return {"podsumowanie": "Student informatyki (Data Science) na Akademii Przykładowej.", "temat": "Aplikacja na staż", "punkty": [],
                "wiadomosc": "Dzień dobry,\n\naplikuję na to stanowisko. Studiuję informatykę na Akademii Przykładowej i od kilku lat pomagam w biurze przy sprawach związanych z informatyką. Kieruję też Uczelnianą Komisją Stypendialną. Jestem dostępny od zaraz, do pełnego etatu.\n\nPozdrawiam\nJan Przykładowy"}

    def stoi(self):
        return self._stoi


def czekajace(cfg, baza, oferta):
    from datetime import date, timedelta
    from app.paczka import edytuj, przygotuj
    dodaj = lambda n, tytul, **k: baza.dodaj(oferta(url=f"https://www.pracuj.pl/praca/x,oferta,{n}", portal_id=str(n), tytul=tytul, firma=f"Firma {n}", **k), "czeka_na_decyzje")
    ids = {"zwykla": dodaj(1, "Staż A"), "pilna": dodaj(2, "Staż B", wygasa=str(date.today() + timedelta(days=1))), "moja": dodaj(3, "Staż C"), "odrzucona": dodaj(4, "Staż D")}
    baza.zapisz_pola(ids["zwykla"], punkty=90)
    for i in ids.values():
        przygotuj(cfg, baza, i)
    edytuj(cfg, baza, ids["moja"], {"temat": "Mój własny temat"})
    baza.status(ids["odrzucona"], "nie_wysylaj", "")
    return ids


def test_przepisuje_tylko_cv_z_regul_od_najpilniejszych(cfg, baza, oferta):
    ids = czekajace(cfg, baza, oferta)
    przed = {k: baza.paczka(i)["wersja"] for k, i in ids.items()}
    assert pipeline.do_przepisania(baza) == [ids["pilna"], ids["zwykla"]]
    m = Redaktor()
    w = pipeline.przepisz_cv(cfg, baza, m, rownolegle=1)
    assert w == {"wszystkie": 2, "przepisane": 2, "bez_zmian": 0, "przerwane": ""} and m.tytuly == ["Staż B", "Staż A"]
    for k in ("pilna", "zwykla"):
        p = baza.paczka(ids[k])
        assert p["autor"] == "llm" and p["wersja"] != przed[k] and p["temat"] == "Aplikacja na staż"
    assert baza.paczka(ids["moja"])["wersja"] == przed["moja"] and baza.paczka(ids["odrzucona"])["wersja"] == przed["odrzucona"]
    assert not baza.wiele("SELECT * FROM zgody") and baza.liczniki()["czeka_na_decyzje"] == 3 and not baza.liczniki()["wyslana"]
    assert pipeline.do_przepisania(baza) == [] and pipeline.POSTEP["trwa"] is False


def test_przepisywanie_staje_gdy_model_nie_dziala(cfg, baza, oferta):
    ids = czekajace(cfg, baza, oferta)
    przed = {k: baza.paczka(i)["wersja"] for k, i in ids.items()}
    m = Redaktor(blad="Google zgłasza brak środków", stoi="Google zgłasza brak środków")
    w = pipeline.przepisz_cv(cfg, baza, m, rownolegle=1)
    assert w["przepisane"] == 0 and "środków" in w["przerwane"] and len(m.tytuly) == 1                 # nie pyta o kolejne oferty
    assert {k: baza.paczka(i)["wersja"] for k, i in ids.items()} == przed
    m = Redaktor(blad="dziwna odpowiedź")                                                            # pojedynczy błąd nie zatrzymuje reszty
    assert pipeline.przepisz_cv(cfg, baza, m, rownolegle=2)["bez_zmian"] == 2 and len(m.tytuly) == 2


def test_przepisywanie_nie_rusza_zmian_z_ostatniej_chwili(cfg, baza, oferta):
    from app.paczka import edytuj
    ids = czekajace(cfg, baza, oferta)
    baza.status(ids["zwykla"], "nie_wysylaj", "")
    m = Redaktor(w_trakcie=lambda: edytuj(cfg, baza, ids["pilna"], {"temat": "Poprawka w trakcie"}))
    assert pipeline.przepisz_cv(cfg, baza, m, rownolegle=1)["przepisane"] == 0
    assert baza.paczka(ids["pilna"])["temat"] == "Poprawka w trakcie" and baza.paczka(ids["pilna"])["autor"] == "edycja"


def test_przepisywanie_mozna_zatrzymac(cfg, baza, oferta):
    czekajace(cfg, baza, oferta)
    m = Redaktor(w_trakcie=pipeline.DOSC.set)
    w = pipeline.przepisz_cv(cfg, baza, m, rownolegle=1)
    assert len(m.tytuly) == 1 and w["przepisane"] == 1 and w["przerwane"] == "" and len(pipeline.do_przepisania(baza)) == 1
