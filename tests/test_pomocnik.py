"""Dodatek w prawdziwej przeglądarce. „Wyślij” w aplikacji otwiera formularz, pomocnik go wypełnia, a wysyła dopiero człowiek."""
import json
import re
import shutil
import socket
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.config import KATALOG
from app.submit import przekazanie, wysylka
from app.web.serwer import utworz

from test_pracuj_formularze import FIRMA, U_FIRMY, Portal, erecruiter, pole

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

# Formularz z komponentów (jak w SmartRecruiters): pola, etykiety i przyciski są w shadow DOM, a strona zna tylko to, co zgłosi komponent
KOMPONENTY = """<main id=s1><oc-title>Easy Apply</oc-title><div><oc-text>Choose an option to autocomplete your application. You can still fill your profile manually.</oc-text><div><spl-dropzone id=parse></spl-dropzone></div></div>
<div><oc-text>Fields marked with * are required.</oc-text><div><button type=button aria-label="Upload profile image"></button><input type=file id=avatar aria-label="Upload profile image" accept=".bmp,.gif,.jfif,.jpeg,.jpg,.png,.tif,.tiff,.webp" style="display:none"></div></div>
<spl-input id=first label="First name" required></spl-input><spl-input id=last label="Last name" required></spl-input><spl-input id=mail type=email label=Email required></spl-input><spl-input id=mail2 type=email label="Confirm your email" required></spl-input>
<spl-autocomplete id=city label=City></spl-autocomplete><spl-phone-field id=phone></spl-phone-field><spl-input id=li label=LinkedIn></spl-input><spl-input id=fb label=Facebook></spl-input><spl-input id=x label="X (fka Twitter)"></spl-input><spl-input id=www label=Website></spl-input>
<div><oc-title>Resume</oc-title><spl-dropzone id=resume></spl-dropzone></div><div><oc-title>Message to the Hiring Team</oc-title><div><spl-textarea id=msg label="Let the company know about your interest working there"></spl-textarea></div></div><spl-button id=next>Next</spl-button></main>
<main id=s2 hidden>%s<spl-checkbox id=zgoda>I consent to the processing of my personal data for future recruitment</spl-checkbox><spl-button id=submit>Submit</spl-button></main><style>[hidden]{display:none!important}oc-title,oc-text,spl-input,spl-button{display:block}</style>
<script>
const stan = {}, pliki = {}, S = (n, html, po) => customElements.define(n, class extends HTMLElement { connectedCallback() { if (this.shadowRoot) return; const r = this.attachShadow({mode: 'open'}); r.innerHTML = html(this); if (po) po(this, r); } });
const zglos = (h, r) => { const i = r.querySelector('input, textarea'); i.addEventListener('input', () => h.dispatchEvent(new CustomEvent('splChange', {bubbles: true, composed: true, detail: i.value}))); };
S('spl-input', h => `<div><label for=p>${h.getAttribute('label') || ''}${h.hasAttribute('required') && h.getAttribute('label') ? '<span>*</span>' : ''}</label><div><div></div><div><input id=p type=${h.getAttribute('type') || 'text'} aria-required=${h.hasAttribute('required')} ${h.hasAttribute('lista') ? 'role=combobox aria-autocomplete=list' : ''}></div></div></div>`, zglos);
S('spl-textarea', h => `<label for=p>${h.getAttribute('label')}</label><div><textarea id=p></textarea></div>`, zglos);
S('spl-phone-field', () => `<div><div><label>Phone number<span>*</span></label><div><spl-tooltip><button type=button aria-label="Country code">+48</button></spl-tooltip><spl-tooltip><spl-input type=tel required></spl-input></spl-tooltip></div></div></div>`);
S('spl-autocomplete', h => `<div><spl-input lista label=${h.getAttribute('label')}></spl-input></div><ul role=listbox></ul>`, (h, r) => {
  r.addEventListener('splChange', e => { e.stopPropagation(); const u = r.querySelector('ul'); u.innerHTML = ''; if (e.detail) setTimeout(() => { for (const m of BRAK_MIAST ? [] : ['Warsong, Australia', 'Warsaw, Poland']) { const o = document.createElement('li'); o.setAttribute('role', 'option'); o.textContent = m; o.onclick = () => { r.querySelector('spl-input').shadowRoot.querySelector('input').value = m; stan[h.id] = m; u.innerHTML = ''; }; u.append(o); } }, 500); }); });
S('spl-dropzone', () => `<label for=p>Choose a file or drop it here</label><input id=p type=file accept=".doc,.pdf,.png">`, (h, r) => { r.querySelector('input').onchange = e => { const f = e.target.files[0]; r.innerHTML = '<div role=progressbar style="width:9px;height:9px"></div>'; setTimeout(() => { pliki[h.id] = (pliki[h.id] || []).concat(f); r.innerHTML = '<div><span></span><button type=button aria-label=Remove></button></div>'; r.querySelector('span').textContent = f.name; }, 2500); }; });
S('spl-select', h => `<label for=p>${h.getAttribute('label')}<span>*</span></label><button id=p type=button aria-haspopup=listbox>Select</button>`);
S('spl-button', () => '<button type=button><slot></slot></button>');
S('spl-checkbox', () => '<label><input type=checkbox><span><slot></slot></span></label>', (h, r) => { r.querySelector('input').onchange = e => { stan[h.id] = e.target.checked; }; });
document.addEventListener('splChange', e => { stan[e.composedPath().find(x => x.id && x.id !== 'p').id] = e.detail; });
next.onclick = () => { if (stan.first && stan.last && stan.mail === stan.mail2 && stan.phone && !document.querySelector('#resume').shadowRoot.querySelector('[role=progressbar]')) { s1.hidden = true; s2.hidden = false; } };
document.querySelector('#submit').onclick = () => { const d = new FormData(); for (const [k, v] of Object.entries(stan)) d.append(k, v); for (const [k, v] of Object.entries(pliki)) for (const f of v) d.append('plik_' + k, f); fetch('/odbior', {method: 'POST', body: d}).then(() => { document.body.innerHTML = '<h1>Thank you for applying</h1>'; }); };
</script>"""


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
            return self.odpowiedz({"/kroki": KROKI, "/komponenty": "<script>const BRAK_MIAST = false</script>" + KOMPONENTY.replace("%s", ""),
                                 "/z-listami": "<script>const BRAK_MIAST = true</script>" + KOMPONENTY.replace("%s", '<spl-select id=skad label="How did you hear about us?"></spl-select>')}.get(self.path, U_FIRMY))
        return self.odpowiedz({"wlasny": Portal.wlasny(), "opcjonalny": Portal.wlasny(True),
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
    Portal.odebrane, Portal.pliki, Portal.konto, Portal.dziekuje, Portal.strona, Portal.skrot, Portal.bez_usuwania, Portal.otwiera, Portal.wgrania = [], ["20r.pdf"], cfg.env("GMAIL_ADRES"), True, "wlasny", 99, False, "onclick", 0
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
        adres, folder = f"http://127.0.0.1:{port}/", dodatek
        oid = w_bazie(aplikuj={"rodzaj": "pracuj", "adres": ADRES}, url=f"https://www.pracuj.pl/praca/x,oferta,{NUMER}", portal_id=NUMER)

        def wyslij(self):
            """Dwa kliknięcia „Wyślij”: pierwsze otwiera podgląd, drugie zatwierdza to, co widać."""
            s = self.ctx.pages[0]
            s.goto(self.adres)
            s.get_by_role("button", name="Wyślij", exact=True).first.click()
            s.get_by_role("heading", name="Co zostanie wysłane").wait_for()
            with self.ctx.expect_page() as nowa:
                s.get_by_role("button", name="Wyślij", exact=True).first.click()
            nowa.value.wait_for_load_state()
            return nowa.value

        def tryb_dewelopera(self):
            """Tak jak w przeglądarce, do której dodatek trafił przyciskiem „Załaduj rozpakowane”. Bez tego Chrome po przeładowaniu go wyłącza."""
            p = self.ctx.new_page()
            p.goto("chrome://extensions")
            p.evaluate("chrome.developerPrivate.updateProfileConfiguration({inDeveloperMode: true})")
            p.close()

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


@pytest.mark.parametrize("strona, cv_konta", [("wlasny", "20r.pdf"), ("wlasny", "CV_Jan_Przykladowy_PL.pdf"), ("opcjonalny", "CV_Jan_Przykladowy.pdf")])
def test_formularz_pracuj_wypelnia_pomocnik_a_wysyla_czlowiek(swiat, cfg, baza, strona, cv_konta):
    Portal.strona, Portal.pliki = strona, [cv_konta]
    f = swiat.wyslij()
    assert "Gotowe" in swiat.mowi(f, "Gotowe") and swiat.ctx.pages[0].evaluate("document.documentElement.dataset.pomocnik") == przekazanie.wersja_pomocnika()
    p = baza.paczka(swiat.oid)
    assert f.input_value("[name=phoneNumber]") == "000000000" and f.input_value("[name=message]") == p["wiadomosc"] and f.is_checked("[name=consents]") and f.input_value("[name=email]") == cfg.env("GMAIL_ADRES")
    assert p["pdf"].rsplit("/", 1)[-1] in f.inner_text("#cv") and cv_konta not in f.inner_text("body")
    time.sleep(1.5)
    assert Portal.odebrane == [] and baza.oferta(swiat.oid)["status"] == "do_recznego"                 # bez Twojego kliknięcia nic nie wychodzi
    f.get_by_role("button", name="Wyślij formularz").click()
    assert swiat.status("wyslana"), baza.historia(swiat.oid)
    [t] = Portal.odebrane
    assert (cfg.dane_dir / p["pdf"]).read_bytes()[:400] in t and cv_konta.encode() not in t and pole(t.decode("latin-1"), "optionalMessage") == "1"
    assert "Wysłane" in swiat.mowi(f, "Wysłane") and "wyslana" in baza.historia(swiat.oid)[-1]["opis"] and not przekazanie._ZADANIA


def test_erecruiter_przezywa_przeladowania_i_zostawia_pytanie(swiat, baza):
    """Stary eRecruiter przeładowuje stronę po każdym pliku. Pytania o Excela nie ma w CV, więc zostaje dla człowieka."""
    Portal.strona, Portal.pliki = "erecruiter", ["CV_Jan_Przykladowy_PL.pdf", "stare.docx", "CV_Jan_Przykladowy_Przyklad.pdf"]      # ostatni ma nazwę jak nasz, ale to plik z wcześniejszej próby
    f = swiat.wyslij()
    t = swiat.mowi(f, "Uzupełnij", 60)
    assert "MS Excel" in t and "Wyślij" in t and Portal.odebrane == [] and Portal.pliki == ["CV_Jan_Przykladowy_Przyklad.pdf"] == [baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1]] and Portal.wgrania == 1
    assert f.is_checked('[name="ctl00$cbxConsent"]') and f.is_checked('[name="ctl01$cbxConsent"]') and f.input_value('[name="ctl47$tbCity"]') == "Warszawa" and f.input_value('[name="ctl33$tbCellPhone"]') == "000000000"
    f.evaluate("document.querySelector('.multiSelectContent').style.display = 'block'")
    f.locator('[name="ctl89$lstOptions$1"]').check()
    f.locator('input[value="Wyślij"]').click()
    assert swiat.status("wyslana") and len(Portal.odebrane) == 1


def test_skrocona_nazwa_cv_w_formularzu(swiat, baza):
    Portal.pliki, Portal.skrot, Portal.otwiera = ["CV_Jan_Przykladowy_Pracuj_2026.pdf"], 25, "onpointerdown"            # a menu „Więcej” nie reaguje na samo kliknięcie z kodu
    f = swiat.wyslij()
    assert "Dołączone CV: " + baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1] in swiat.mowi(f, "Gotowe") and "Pracuj" not in f.inner_text("#cv")


def test_cv_wybrane_przez_ciebie_zostaje(swiat, baza):
    """„Zmień CV” na stronie to Twoja decyzja: pomocnik jej nie cofa, tylko mówi, że w formularzu jest inny plik."""
    f = swiat.wyslij()
    swiat.mowi(f, "Gotowe")
    f.get_by_role("button", name="Zmień CV").click()
    f.locator("dialog[open] p", has_text="CV_Jan_Przykladowy_PL.pdf").get_by_role("button", name="Wybierz").click()
    t = swiat.mowi(f, "jest teraz CV")
    assert "CV_Jan_Przykladowy_PL.pdf" in t and baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1] in t and "Kopiuj ścieżkę do CV" in t
    time.sleep(2)
    assert "CV_Jan_Przykladowy_PL.pdf" in f.inner_text("#cv")
    f.reload()                                                                                          # po odświeżeniu formularz znów ma CV z konta
    assert "Dołączone CV: " + baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1] in swiat.mowi(f, "Gotowe") and "Przyklad.pdf" in f.inner_text("#cv")


def test_gdy_cv_nie_da_sie_podmienic_mowi_o_tym(swiat, baza):
    """Lepiej powiedzieć, że w formularzu jest złe CV, niż uznać je za właściwe."""
    Portal.pliki, Portal.bez_usuwania = ["CV_Jan_Przykladowy_PL.pdf"], True
    f = swiat.wyslij()
    t, nazwa = swiat.mowi(f, "Uzupełnij", 45), baza.paczka(swiat.oid)["pdf"].rsplit("/", 1)[-1]
    assert "w formularzu jest „CV_Jan_Przykladowy_PL.pdf”" in t and nazwa in t and "Gotowe" not in t and Portal.odebrane == []
    sciezka = next(w for w in t.split("\n") if w.endswith(nazwa) and "wyslane" in w)                 # wystarczy wkleić ją w oknie wyboru pliku
    assert Path(sciezka).read_bytes()[:4] == b"%PDF"
    f.evaluate("() => { plik = null; karta(); }")                                                       # gdy zdejmiesz stare CV ręcznie, właściwe dodaje już pomocnik
    assert "Dołączone CV: " + nazwa in swiat.mowi(f, "Gotowe") and nazwa in f.inner_text("#cv")


def test_pomocnik_sam_wczytuje_nowa_wersje(swiat, monkeypatch):
    """Dodatek dowiaduje się o nowej wersji od strony Aplikatora, więc musi się jej zgłaszać po każdym odświeżeniu, a nie tylko zaraz po dodaniu."""
    s, nowa = swiat.ctx.pages[0], "99.0.0"

    def widzi(wersja):
        for _ in range(100):
            if s.evaluate("document.documentElement.dataset.pomocnik") == wersja:
                return True
            time.sleep(0.1)
        return False
    swiat.tryb_dewelopera()
    time.sleep(3)                       # dodatek jest w przeglądarce od dawna
    for _ in range(2):
        s.goto(swiat.adres)
        assert widzi(przekazanie.wersja_pomocnika())
    m = json.loads((swiat.folder / "manifest.json").read_text(encoding="utf-8"))
    (swiat.folder / "manifest.json").write_text(json.dumps(m | {"version": nowa}), encoding="utf-8")
    js = (swiat.folder / "pomocnik.js").read_text(encoding="utf-8")
    (swiat.folder / "pomocnik.js").write_text(js.replace(" Dołączone CV: ", " Nowa wersja dołączyła CV: "), encoding="utf-8")
    monkeypatch.setattr(przekazanie, "wersja_pomocnika", lambda: nowa)
    s.reload()
    assert widzi(nowa)
    f = swiat.wyslij()
    assert "uruchom start.bat" in swiat.mowi(f, "działa jeszcze stara") and f.input_value("[name=message]") == ""
    assert len(swiat.ctx.pages) == 2    # formularz otwiera tylko najnowsza kopia dodatku
    monkeypatch.setattr(przekazanie, "PROGRAM", nowa)           # po ponownym uruchomieniu aplikacji
    f.reload()
    assert "Nowa wersja dołączyła CV: CV_Jan_Przykladowy" in swiat.mowi(f, "Gotowe")


def test_stary_pomocnik_nie_wypelnia_po_cichu(swiat, monkeypatch):
    """Dodatek wczytany z innego folderu zostaje przy swojej wersji. Formularza nie wypełnia, mówi, co zrobić, i nie przeładowuje się w kółko."""
    swiat.tryb_dewelopera()
    monkeypatch.setattr(przekazanie, "wersja_pomocnika", lambda: "99.0.0")
    swiat.ctx.pages[0].goto(swiat.adres)
    time.sleep(3)
    f = swiat.wyslij()
    assert "chrome://extensions" in swiat.mowi(f, "stara wersja pomocnika") and f.input_value("[name=message]") == "" and Portal.odebrane == []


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


def test_formularz_z_komponentow(swiat, cfg, baza):
    """Pola w shadow DOM: zwykłe przeszukanie strony ich nie widzi. CV ma trafić do „Resume”, a nie do zdjęcia ani do wczytywania danych z CV."""
    Portal.strona = "firma"
    f = swiat.wyslij()
    f.goto("http://kariera.firma-testowa.pl/komponenty")
    time.sleep(1)
    swiat.ikona(f)
    p = baza.paczka(swiat.oid)
    nazwa = p["pdf"].rsplit("/", 1)[-1]
    assert f"Dołączone CV: {nazwa}" in swiat.mowi(f, "kliknij „Submit”", 45)                                # sam przeszedł na drugą stronę, a wysłanie zostawił
    d = cfg.dane_osobowe
    assert f.evaluate("stan") == {"first": "Jan", "last": "Przykładowy", "mail": d["email"], "mail2": d["email"], "city": "Warsaw, Poland", "phone": "000000000", "li": d["linkedin"], "www": d["github"], "msg": p["wiadomosc"], "zgoda": True}
    assert f.evaluate("Object.entries(pliki).map(([k, v]) => [k, v.map(f => f.name)])") == [["resume", [nazwa]]] and f.evaluate("avatar.files.length") == 0 and Portal.odebrane == []
    f.get_by_role("button", name="Submit").click()
    assert swiat.status("wyslana") and len(Portal.odebrane) == 1 and b"%PDF" in Portal.odebrane[0]


def test_listy_w_komponentach(swiat):
    """Miasto spoza podpowiedzi strona by odrzuciła, więc pole zostaje puste. O obowiązkowej liście z przycisku pomocnik mówi, bo sam jej nie ustawi."""
    Portal.strona = "firma"
    f = swiat.wyslij()
    f.goto("http://kariera.firma-testowa.pl/z-listami")
    time.sleep(1)
    swiat.ikona(f)
    t = swiat.mowi(f, "kliknij „Submit”", 45)
    assert "How did you hear about us?" in t and "Gotowe" not in t and "Country code" not in t
    assert "city" not in f.evaluate("stan") and f.evaluate("city.shadowRoot.querySelector('spl-input').shadowRoot.querySelector('input').value") == ""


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
