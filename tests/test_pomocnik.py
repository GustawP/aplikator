"""Dodatek w prawdziwej przeglądarce. „Wyślij” w aplikacji otwiera formularz, pomocnik go wypełnia, a wysyła dopiero człowiek."""
import json
import re
import shutil
import socket
import threading
import time
from http.server import ThreadingHTTPServer

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.config import KATALOG
from app.submit import przekazanie, wysylka
from app.web.serwer import utworz

from test_pracuj_formularze import FIRMA, OPCJONALNE, U_FIRMY, WLASNY, Portal, erecruiter, pole

NUMER = "1005238447"
ADRES = f"http://www.pracuj.pl/aplikuj/stazysta-it-warszawa,oferta,{NUMER}"
SPRAWDZANIE = """<div id=c><h1>www.pracuj.pl</h1><h2>Sprawdzanie, czy jesteś człowiekiem. Może to potrwać kilka sekund.</h2><input type=hidden name=cf-turnstile-response>
<button id=czlowiek onclick="document.querySelector('#c').remove(); document.body.insertAdjacentHTML('beforeend', '<form><label>Imię<input name=firstName></label><label>E-mail<input type=email name=email></label><label>CV<input type=file name=cv></label><button type=button>Wyślij</button></form>')">Nie jestem robotem</button>
<p>Ray ID: 0123456789abcdef</p><p>Wydajność i bezpieczeństwo dzięki Cloudflare</p></div>"""
KROKI = """<form onsubmit="fetch('/odbior',{method:'POST',body:new FormData(this)}).then(() => document.body.innerHTML = '<h1>Dziękujemy za złożenie aplikacji</h1>');return false">
<div id=k1><label>Imię i nazwisko *<input name=kto required></label><label>E-mail *<input type=email name=mail required></label><button type=button onclick="if (document.querySelector('[name=kto]').value) { k1.hidden = true; k2.hidden = false; }">Dalej</button></div>
<div id=k2 hidden><label>Telefon<input type=tel name=tel></label><label>CV *<input type=file name=cv></label><button type=button onclick="k2.hidden = true; k3.hidden = false">Następny krok</button></div>
<div id=k3 hidden><label><input type=checkbox name=rodo required>Wyrażam zgodę na przetwarzanie moich danych w celu rekrutacji *</label><label><input type=checkbox name=przyszle>Wyrażam zgodę na udział w przyszłych rekrutacjach</label>
<label><input type=checkbox name=news>Chcę otrzymywać newsletter</label><button>Wyślij aplikację</button></div></form><style>[hidden]{display:none}</style>"""


class Witryny(Portal):
    def do_GET(self):
        host = self.headers["Host"]
        if host.startswith("www.pracuj.pl") and Portal.strona == "erecruiter":
            self.send_response(302)
            self.send_header("Location", "http://system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx")
            self.end_headers()
            return None
        if host.startswith("system.erecruiter.pl"):
            return self.odpowiedz(erecruiter(Portal.pliki))
        if host.startswith("kariera."):
            return self.odpowiedz(KROKI if self.path == "/kroki" else U_FIRMY)
        return self.odpowiedz({"wlasny": WLASNY % {"opcjonalne": "", "ma_opcje": "false", "konto": Portal.konto}, "opcjonalny": WLASNY % {"opcjonalne": OPCJONALNE, "ma_opcje": "true", "konto": Portal.konto},
                               "firma": FIRMA, "sprawdzanie": SPRAWDZANIE}.get(Portal.strona, "<h1>Oferty pracy</h1><input name=szukaj placeholder='Miejscowość'>"))


@pytest.fixture(scope="module")
def witryny():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Witryny)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port
    s.shutdown()


@pytest.fixture
def swiat(witryny, cfg, baza, w_bazie, tmp_path, monkeypatch):
    """Działająca aplikacja, przeglądarka z dodatkiem i strony portali podstawione lokalnie."""
    from playwright.sync_api import sync_playwright
    with socket.socket() as g:
        g.bind(("127.0.0.1", 0))
        port = g.getsockname()[1]
    monkeypatch.setattr(type(cfg), "port", property(lambda s: port))
    monkeypatch.setattr(przekazanie, "_ZADANIA", {})
    Portal.odebrane, Portal.pliki, Portal.konto, Portal.dziekuje, Portal.strona = [], ["20r.pdf"], cfg.env("GMAIL_ADRES"), True, "wlasny"
    serwer = uvicorn.Server(uvicorn.Config(utworz(cfg, baza, z_harmonogramem=False), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=serwer.run, daemon=True).start()

    dodatek = tmp_path / "pomocnik"
    shutil.copytree(KATALOG / "pomocnik", dodatek)
    (dodatek / "tlo.js").write_text((dodatek / "tlo.js").read_text(encoding="utf-8").replace("127.0.0.1:8765", f"127.0.0.1:{port}"), encoding="utf-8")
    m = json.loads((dodatek / "manifest.json").read_text(encoding="utf-8"))
    m["content_scripts"][0]["matches"] = [x.replace("https", "http") for x in m["content_scripts"][0]["matches"]]
    m["host_permissions"] += m["content_scripts"][0]["matches"] + ["http://*.firma-testowa.pl/*"]                            # zamiast kliknięcia ikony, którego nie da się tu zrobić
    (dodatek / "manifest.json").write_text(json.dumps(m), encoding="utf-8")

    class S:
        oid = w_bazie(aplikuj={"rodzaj": "pracuj", "adres": ADRES}, url=f"https://www.pracuj.pl/praca/x,oferta,{NUMER}", portal_id=NUMER)

        def wyslij(self):
            """Dwa kliknięcia „Wyślij”: pierwsze otwiera podgląd, drugie zatwierdza to, co widać."""
            s = self.ctx.pages[0]
            s.goto(f"http://127.0.0.1:{port}/")
            s.get_by_role("button", name="Wyślij", exact=True).first.click()
            s.get_by_role("heading", name="Co zostanie wysłane").wait_for()
            with self.ctx.expect_page() as nowa:
                s.get_by_role("button", name="Wyślij", exact=True).first.click()
            nowa.value.wait_for_load_state()
            return nowa.value

        def ikona(self, strona):
            self.ctx.service_workers[0].evaluate("async u => { const [t] = (await chrome.tabs.query({})).filter(t => t.url === u); chrome.action.onClicked.dispatch(t); }", strona.url)

        def mowi(self, strona, co, sekundy=25):
            napis = ""
            for _ in range(sekundy * 5):
                try:
                    napis = strona.locator("#aplikator-pomocnik section").inner_text(timeout=200)
                    if re.search(co, napis):
                        return napis
                except Exception:           # strona się przeładowuje albo okienka jeszcze nie ma
                    pass
                time.sleep(0.2)
            raise AssertionError(f"pomocnik nie powiedział „{co}”, tylko: {napis!r}")

        def status(self, na, sekundy=8):
            for _ in range(sekundy * 10):
                if baza.oferta(self.oid)["status"] == na:
                    return True
                time.sleep(0.1)
            return False
    x = S()
    with sync_playwright() as pw:
        x.ctx = pw.chromium.launch_persistent_context(str(tmp_path / "chrome"), channel="chromium", headless=True, args=[
            f"--disable-extensions-except={dodatek}", f"--load-extension={dodatek}",
            f"--host-resolver-rules=MAP *.pracuj.pl 127.0.0.1:{witryny}, MAP *.erecruiter.pl 127.0.0.1:{witryny}, MAP *.firma-testowa.pl 127.0.0.1:{witryny}"])
        if not x.ctx.service_workers:
            x.ctx.wait_for_event("serviceworker", timeout=15000)
        yield x
        x.ctx.close()
    serwer.should_exit = True


@pytest.mark.parametrize("strona", ["wlasny", "opcjonalny"])
def test_formularz_pracuj_wypelnia_pomocnik_a_wysyla_czlowiek(swiat, cfg, baza, strona):
    Portal.strona = strona
    f = swiat.wyslij()
    assert "Gotowe" in swiat.mowi(f, "Gotowe") and swiat.ctx.pages[0].evaluate("document.documentElement.dataset.pomocnik") == przekazanie.wersja_pomocnika()
    p = baza.paczka(swiat.oid)
    assert f.input_value("[name=phoneNumber]") == "000000000" and f.input_value("[name=message]") == p["wiadomosc"] and f.is_checked("[name=consents]") and f.input_value("[name=email]") == cfg.env("GMAIL_ADRES")
    assert p["pdf"].rsplit("/", 1)[-1] in f.inner_text("#cv") and "20r.pdf" not in f.inner_text("body")
    time.sleep(1.5)
    assert Portal.odebrane == [] and baza.oferta(swiat.oid)["status"] == "do_recznego"                 # bez Twojego kliknięcia nic nie wychodzi
    f.get_by_role("button", name="Wyślij formularz").click()
    assert swiat.status("wyslana"), baza.historia(swiat.oid)
    [t] = Portal.odebrane
    assert (cfg.dane_dir / p["pdf"]).read_bytes()[:400] in t and b"20r.pdf" not in t and pole(t.decode("latin-1"), "optionalMessage") == "1"
    assert "Wysłane" in swiat.mowi(f, "Wysłane") and "wyslana" in baza.historia(swiat.oid)[-1]["opis"] and not przekazanie._ZADANIA


def test_erecruiter_przezywa_przeladowania_i_zostawia_pytanie(swiat, baza):
    """Stary eRecruiter przeładowuje stronę po każdym pliku. Pytania o Excela nie ma w CV, więc zostaje dla człowieka."""
    Portal.strona, Portal.pliki = "erecruiter", ["20r.pdf", "stare.docx"]
    f = swiat.wyslij()
    t = swiat.mowi(f, "Uzupełnij", 60)
    assert "MS Excel" in t and "Wyślij" in t and Portal.odebrane == [] and [x for x in Portal.pliki] == [baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1]]
    assert f.is_checked('[name="ctl00$cbxConsent"]') and f.is_checked('[name="ctl01$cbxConsent"]') and f.input_value('[name="ctl47$tbCity"]') == "Warszawa" and f.input_value('[name="ctl33$tbCellPhone"]') == "000000000"
    f.evaluate("document.querySelector('.multiSelectContent').style.display = 'block'")
    f.locator('[name="ctl89$lstOptions$1"]').check()
    f.locator('input[value="Wyślij"]').click()
    assert swiat.status("wyslana") and len(Portal.odebrane) == 1


def test_strona_firmy_po_kliknieciu_ikony(swiat):
    Portal.strona = "firma"
    f = swiat.wyslij()
    assert "Alt+A" in swiat.mowi(f, "Kontynuuj aplikowanie")
    with swiat.ctx.expect_page() as nowa:
        f.get_by_role("button", name="Kontynuuj aplikowanie").click()
    k = nowa.value
    k.wait_for_load_state()
    time.sleep(1)
    assert k.locator("#aplikator-pomocnik").count() == 0 and k.input_value("[name=fn]") == ""            # bez ikony pomocnik nie rusza stron firm
    swiat.ikona(k)
    assert "Why us" in swiat.mowi(k, "Uzupełnij") and k.input_value("[name=fn]") == "Jan" and k.evaluate("document.querySelector('[name=cv]').files.length") == 1 and Portal.odebrane == []


def test_formularz_na_kilka_stron_ze_zgodami(swiat):
    """Pomocnik sam przechodzi przez kolejne strony i zaznacza zgody rekrutacyjne, a na ostatniej czeka na człowieka."""
    swiat.wyslij()
    k = swiat.ctx.new_page()
    k.goto("http://kariera.firma-testowa.pl/kroki")
    swiat.ikona(k)
    assert "Wyślij aplikację" in swiat.mowi(k, "Gotowe", 45)
    assert k.locator("#k3").is_visible() and k.is_checked("[name=rodo]") and k.is_checked("[name=przyszle]") and not k.is_checked("[name=news]") and Portal.odebrane == []
    k.get_by_role("button", name="Wyślij aplikację").click()
    assert swiat.status("wyslana")
    assert pole(Portal.odebrane[0].decode("latin-1"), "kto").encode("latin-1").decode() == "Jan Przykładowy" and b"%PDF" in Portal.odebrane[0]


def test_mowi_ze_zalogowane_jest_inne_konto(swiat):
    Portal.konto = "stare@konto.pl"
    t = swiat.mowi(swiat.wyslij(), "Gotowe")
    assert "stare@konto.pl" in t and "nie zobaczy odpowiedzi" in t


def test_przy_sprawdzaniu_czeka_na_czlowieka(swiat):
    Portal.strona = "sprawdzanie"
    f = swiat.wyslij()
    assert "Przejdź to sam" in swiat.mowi(f, "człowiekiem")
    time.sleep(2)
    assert f.locator("#czlowiek").is_visible()                              # niczego tam nie klika
    f.click("#czlowiek")
    swiat.mowi(f, "Gotowe")
    assert f.input_value("[name=firstName]") == "Jan"


def test_twojej_poprawki_nie_zmienia(swiat):
    f = swiat.wyslij()
    swiat.mowi(f, "Gotowe")
    f.fill("[name=phoneNumber]", "111222333")
    f.evaluate("document.forms[0].insertAdjacentHTML('beforeend', '<label>Miejscowość<input name=miasto></label>')")
    for _ in range(80):
        if f.input_value("[name=miasto]"):
            break
        time.sleep(0.1)
    assert f.input_value("[name=miasto]") == "Warszawa" and f.input_value("[name=phoneNumber]") == "111222333"


def test_bez_klikniecia_w_aplikacji_nic_nie_robi(swiat):
    f = swiat.ctx.new_page()
    f.goto(ADRES)
    time.sleep(2.5)
    assert f.locator("#aplikator-pomocnik").count() == 0 and f.input_value("[name=message]") == ""
    swiat.wyslij()
    f.goto(ADRES.replace(NUMER, "1009999999"))                               # formularz innej oferty
    time.sleep(2.5)
    assert f.locator("#aplikator-pomocnik").count() == 0 and f.input_value("[name=message]") == ""
    Portal.strona = "inna"
    f.goto("http://www.pracuj.pl/praca")
    time.sleep(1.5)
    assert f.input_value("[name=szukaj]") == ""


def test_dane_dostaje_tylko_dodatek(cfg, baza, w_bazie, monkeypatch):
    monkeypatch.setattr(przekazanie, "_ZADANIA", {})
    oid = w_bazie(aplikuj={"rodzaj": "pracuj", "adres": ADRES})
    p = baza.paczka(oid)
    app = utworz(cfg, baza, z_harmonogramem=False)
    with TestClient(app, base_url="http://127.0.0.1:8765") as k:
        r = k.post(f"/api/oferty/{oid}/wyslij", json={"wersja": p["wersja"]}, headers={"X-Aplikator": app.state.token})
        assert r.json() == {"ok": True, "otworz": ADRES} and baza.oferta(oid)["status"] == "do_recznego"
        for naglowki in ({}, {"Origin": "https://www.pracuj.pl"}, {"Origin": "chrome-extension://aaaabbbbccccddddeeeeffffgggghhhh"}, {"X-Aplikator": app.state.token}):
            assert k.post("/api/pomocnik/zadanie", json={"adres": ADRES}, headers=naglowki).status_code == 403
        dodatek = {"Origin": przekazanie.pochodzenie()}
        z = k.post("/api/pomocnik/zadanie", json={"adres": ADRES}, headers=dodatek).json()
        assert (z["oid"], z["plik"]) == (oid, p["pdf"].rsplit("/", 1)[-1])
        assert k.post("/api/pomocnik/zadanie", json={"adres": "https://www.linkedin.com/jobs/1", "reczna": True}, headers=dodatek).json() is None
        k.post(f"/api/oferty/{oid}/edytuj", json={"zmiany": {"temat": "Później"}}, headers={"X-Aplikator": app.state.token})
        assert k.post("/api/pomocnik/plik", json={"oid": oid}, headers=dodatek).json()["nazwa"] == z["plik"]
        monkeypatch.setattr(przekazanie, "WAZNE", -1)
        assert k.post("/api/pomocnik/plan", json={"oid": oid, "adres": ADRES}, headers=dodatek).status_code == 409      # zatwierdzenie wygasa


def test_klikniecie_przy_pracuj_niczego_samo_nie_wysyla(cfg, baza, w_bazie, monkeypatch):
    monkeypatch.setattr(wysylka, "wyslij_formularzem", lambda *a, **kw: pytest.fail("okno sterowane przez aplikację"))
    monkeypatch.setattr(przekazanie, "_ZADANIA", {})
    oid = w_bazie(aplikuj={"rodzaj": "pracuj", "adres": ADRES})
    bajty = (cfg.dane_dir / baza.paczka(oid)["pdf"]).read_bytes()
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    o, z = baza.oferta(oid), przekazanie._ZADANIA[oid]
    assert (o["status"], o["wysylka"]) == ("do_recznego", "") and z.pdf.read_bytes() == bajty and z.pdf == cfg.dane_dir / o["pdf_wyslany"]
    assert baza.zgoda(oid, baza.paczka(oid)["wersja"])                       # można kliknąć jeszcze raz, gdy karta się zamknęła
