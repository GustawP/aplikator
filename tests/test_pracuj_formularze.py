"""Trzy rodzaje formularzy, do których prowadzi Pracuj.pl po zalogowaniu. Budowa stron odwzorowana z oryginałów.
Najważniejsze: portal sam dołącza stare CV z konta, a ma pójść to z podglądu."""
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import KATALOG
from app.mastercv import MasterCV
from app.submit import formularz
from app.text import ten_plik
from app.submit.pola import Kontekst

from test_formularz import DANE

NAZWA = "CV_Jan_Przykladowy_Test.pdf"
WIADOMOSC = "Dzień dobry,\n\naplikuję na staż.\n\nPozdrawiam\nJan Przykładowy"

# Formularz Pracuj.pl: karta z CV z konta, pole na plik pojawia się dopiero po „Usuń z formularza”
WLASNY = """<main><h1>Formularz aplikacyjny</h1><form novalidate>
%(opcjonalne)s
<div id=cv></div>
<div><h2>Dodatkowe załączniki</h2><label>Wgraj z dysku<input type=file name=otherFilesChooseFileFromDriveInput data-test=input-fileFromDrive></label></div>
<label for=i>Imię</label><input id=i name=firstName data-test=input-firstName value=Jan>
<label for=n>Nazwisko</label><input id=n name=lastName data-test=input-lastName value=Przykładowy>
<label for=t>Numer telefonu (potrzebny do rekrutacji zdalnej)</label><input id=t type=tel name=phoneNumber data-test=input-phoneNumber>
<label for=e>Adres e-mail</label><input id=e type=email name=email data-test=input-email value="%(konto)s" readonly>
<fieldset><legend>Wiadomość do pracodawcy</legend><label><input type=radio name=optionalMessage data-test=radio-withoutMessage value=0 checked>Pomiń wiadomość</label><label><input type=radio name=optionalMessage data-test=radio-withMessage value=1>Załącz wiadomość</label>
<label for=m>Treść wiadomości</label><textarea id=m name=message maxlength=500></textarea></fieldset>
<label><input type=checkbox name=consents data-test=checkbox-consents-1>Wyrażam zgodę na przetwarzanie przez Firma sp. z o.o. moich danych na potrzeby przyszłych rekrutacji</label><button type=button>więcej</button>
<button type=submit data-test=button-submit>Wyślij formularz</button></form></main>
<dialog><button type=button data-test=gpui-dialog-closeButton></button>Dodawanie pliku</dialog>
<script>
let plik = {nazwa: '%(cv_konta)s', dane: null}, zCv = !%(ma_opcje)s; const cv = document.querySelector('#cv');
function karta() {
  if (!zCv) { cv.innerHTML = '<button type=button data-test=button-selectedCvPrimaryAction></button>'; return; }
  if (plik) {
    cv.innerHTML = '<div data-test=container-fileAdded><div><p><b></b></p><p><span>23.10.2026</span></p></div><div><button type=button><span>Więcej</span></button><button type=button data-test=button-selectedCvPrimaryAction><span>Zmień CV</span></button></div></div><ul hidden><li><button type=button>Pobierz PDF</button></li><li><button type=button id=usun>Usuń z formularza</button></li></ul>';
    cv.querySelector('b').textContent = plik.nazwa.length > %(skrot)s ? plik.nazwa.slice(0, %(skrot)s) + '…' : plik.nazwa; cv.querySelector('[data-test=button-selectedCvPrimaryAction]').onclick = zmien; if (%(bez_usuwania)s) cv.querySelector('#usun').remove(); cv.querySelectorAll('button')[0].%(otwiera)s = () => cv.querySelector('ul').hidden = false; (cv.querySelector('#usun') || {}).onclick = () => { plik = null; karta(); };
  } else {
    cv.innerHTML = '<button type=button data-test=button-filesFromAccount>Wybierz CV z konta</button><label>Wgraj z dysku<input type=file name=cvFilesChooseFileFromDriveInput data-test=input-fileFromDrive></label>';
    cv.querySelector('input').onchange = e => { const f = e.target.files[0]; setTimeout(() => { plik = {nazwa: f.name, dane: f}; karta(); }, 600); };
  }
}
// „Zmień CV” pokazuje pliki zapisane na koncie
function zmien() {
  const d = document.createElement('dialog');
  for (const n of ['20r.pdf', 'CV_Jan_Przykladowy_PL.pdf']) { d.insertAdjacentHTML('beforeend', `<p>${n} <button type=button>Zobacz</button><button type=button>Wybierz</button></p>`); d.lastChild.lastChild.onclick = () => { plik = {nazwa: n, dane: null}; d.remove(); karta(); }; }
  cv.parentElement.append(d); d.showModal();
}
document.querySelectorAll('[name=optionalCV]').forEach(r => r.onchange = () => { zCv = document.querySelector('[data-test=radio-withCV]').checked; karta(); });
karta();
document.forms[0].onsubmit = e => { e.preventDefault(); const d = new FormData(document.forms[0]); d.delete('cvFilesChooseFileFromDriveInput'); d.append('nazwa_cv', zCv && plik ? plik.nazwa : 'BEZ CV'); if (plik && plik.dane) d.append('cv', plik.dane);
  fetch('/odbior', {method: 'POST', body: d}).then(() => { document.body.innerHTML = '<h1>Twoja aplikacja została wysłana</h1>'; }); };
</script>"""
OPCJONALNE = "<p>Nie musisz dodawać CV do tej aplikacji</p><label><input type=radio name=optionalCV data-test=radio-withoutCV value=0 checked>Aplikuję bez CV</label><label><input type=radio name=optionalCV data-test=radio-withCV value=1>Dodaję CV</label>"
FIRMA = "<main><h1>Pracodawca prosi o wypełnienie swojego formularza</h1><button type=button data-test=button-continueApply onclick=\"window.open('http://kariera.firma-testowa.pl/oferta')\">Kontynuuj aplikowanie</button><button type=button>Zapisz ofertę</button></main>"
U_FIRMY = "<form onsubmit=\"fetch('/odbior',{method:'POST',body:new FormData(this)});return false\"><label>First name<input name=fn></label><label>E-mail<input type=email name=em></label><label>Phone<input type=tel name=ph></label><label>Resume<input type=file name=cv></label><label>Why us?<textarea name=why></textarea></label><button>Submit application</button></form>"


WITA = "<p>Dziękujemy za aplikację! Wypełnij jeszcze formularz.</p>"


def erecruiter(pliki, komunikat=WITA):
    """Stary formularz eRecruitera (ASP.NET): każde dodanie i usunięcie pliku przeładowuje stronę."""
    H, lista = '<span class=required>*</span>', lambda nazwa, opis, opcje: (
        f'<div class=grey-box><label class=label-xl><span>{opis}{{H}}</span></label><div class=multiSelect><div class=title>wybierz</div></div><div class="myQuestionSelect multiSelectContent" style="display:none"><table>'
        + "".join(f'<tr><td><span><input id={nazwa}{i} type=checkbox name="{nazwa}$lstOptions${i}" value="{o}"><label for={nazwa}{i}>{o}</label></span></td></tr>' for i, o in enumerate(opcje)) + "</table></div></div>").replace("{H}", H)
    wiersze = "".join(f'<tr><td>{p}</td><td><a class=btn-cloud href="#">Podgląd</a><a class=btn-delete href="javascript:__doPostBack({i})">Usuń</a></td></tr>' for i, p in enumerate(pliki))
    opcje = lambda *o: "".join(f"<option>{x}</option>" for x in o)
    return f"""<script>function __doPostBack(i) {{ document.querySelector('[name=usun]').value = i; document.forms[0].submit(); }}</script><div role=dialog style="min-height:4px"></div>{komunikat}<form method=post enctype=multipart/form-data action=/formularz><input type=hidden name=usun><input type=hidden name=wyslij>
<div class=holder><label class=label-xl>Imię:{H}</label><input class=text type=text name="ctl33$tbName" value=Jan></div><div class=holder><label class=label-xl>Nazwisko:{H}</label><input type=text name="ctl33$tbSurname" value=Przykładowy></div>
<div class=holder><label class=label-xl>E-mail:{H}</label><input type=email name="ctl33$tbMail" value="moje@konto.pl"></div><div class=holder><label class=label-xl>Numer telefonu: {H}</label><input type=text name="ctl33$tbCellPhone" placeholder="Tylko cyfry np. 123456789"></div>
<div class=holder><label class=label-xl>Kraj:{H}</label><select name="ctl47$lstCountries">{opcje('wybierz', 'Polska', 'Niemcy')}</select></div><div class=holder><label class=label-xl>Region/województwo:{H}</label><select name="ctl47$lstRegions"><option>wybierz</option><option selected>lubuskie</option><option>mazowieckie</option></select></div>
<div class=holder><label class=label-xl>Miasto:{H}</label><input type=text name="ctl47$tbCity" value="Łódź"></div>
<table class="grid uploaded-cv-files"><tr><th>Nazwa</th><th>Akcje</th></tr>{wiersze}</table><div class=holder><label class=label-xl>Plik CV:{H}</label><input type=file name="ctl61$fuCv" onchange="document.forms[0].submit()"></div>
<div class=holder><label>Poziom wykształcenia:</label><select name="ctl75$dlstEducationLevels">{opcje('wybierz', 'inżynier')}</select></div><div class=holder><label>Data rozpoczęcia:{H}</label><select name="ctl75$ctrlDateStart$lstYears">{opcje('wybierz', '2023')}</select></div><label><input type=checkbox name="ctl75$cbStillStudying">Nadal studiuję</label><input type=submit value=Dodaj name=dodajszkole>
<div class=holder><label class=label-xl><span>Znajomość języka angielskiego:{H}</span></label><select name="ctl88$dlstOptions">{opcje('wybierz', 'Brak', 'B2 - Pre-advanced', 'C1 - Advanced', 'C2 - Proficient')}</select></div>
{lista('ctl89', 'Proszę określić swoją znajomość programu MS Excel', ['Brak', 'Podstawowa', 'Zaawansowana'])}{lista('ctl90', 'W jakim wymiarze czasu możesz pracować?', ['1 etat', '3/4 etatu', '1/2 etatu'])}
<div class="holder last"><label class=label-xl><span>Od kiedy możesz rozpocząć pracę?{H}</span></label><div><select name="ctl104$ddAvailability">{opcje('wybierz', 'natychmiast', '2 tygodnie')}</select></div></div>
<div><span><input type=checkbox name="ctl00$cbxConsent"></span> Wyrażam zgodę na przetwarzanie przez Firma Polska moich dodatkowych danych osobowych podanych w CV dla potrzeb rekrutacji</div>
<div><span><input type=checkbox name="ctl01$cbxConsent"></span> Wyrażam zgodę na przetwarzanie moich danych osobowych zawartych w dokumentach na potrzeby przyszłych procesów rekrutacji</div>
<input type=button value="Wyślij" onclick="document.querySelector('[name=wyslij]').value=1;document.forms[0].submit()"></form>"""


class Portal(BaseHTTPRequestHandler):
    strona, konto, pliki, odebrane, dziekuje, skrot, bez_usuwania, otwiera, wgrania = "wlasny", "moje@konto.pl", [], [], True, 99, False, "onclick", 0

    @staticmethod
    def wlasny(opcjonalne=False):
        return WLASNY % {"opcjonalne": OPCJONALNE if opcjonalne else "", "ma_opcje": "true" if opcjonalne else "false", "konto": Portal.konto, "cv_konta": Portal.pliki[0], "skrot": Portal.skrot, "bez_usuwania": str(Portal.bez_usuwania).lower(), "otwiera": Portal.otwiera}

    def odpowiedz(self, tresc):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<!doctype html><html><body>{tresc}</body></html>".encode())

    def do_GET(self):
        if self.headers["Host"].startswith("kariera."):
            return self.odpowiedz(U_FIRMY)
        self.odpowiedz({"wlasny": lambda: Portal.wlasny(), "opcjonalny": lambda: Portal.wlasny(True),
                        "erecruiter": lambda: erecruiter(Portal.pliki), "firma": lambda: FIRMA}[Portal.strona]())

    def do_POST(self):
        cialo = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/odbior":
            Portal.odebrane.append(cialo)
            return self.odpowiedz("ok")
        pole = lambda n: (re.search(rb'name="' + re.escape(n.encode()) + rb'"\r\n\r\n(.*?)\r\n', cialo) or [b"", b""])[1].decode()
        if pole("usun"):
            del Portal.pliki[int(pole("usun"))]
        elif n := re.search(rb'name="ctl61\$fuCv"; filename="([^"]+)"', cialo):
            Portal.pliki.append(n[1].decode())
            Portal.wgrania += 1
        if pole("wyslij"):
            Portal.odebrane.append(cialo + b"|PLIKI:" + ",".join(Portal.pliki).encode())
            return self.odpowiedz("<p>Twoja aplikacja została wysłana</p>" if Portal.dziekuje else erecruiter(Portal.pliki, WITA + "<b>Pole wymagane</b>"))
        self.odpowiedz(erecruiter(Portal.pliki))

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def serwer():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Portal)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port
    s.shutdown()


@pytest.fixture
def wyslij(serwer, cfg, tmp_path, monkeypatch):
    def kontekst(pw, c, widoczna):
        c.profil_dir.mkdir(parents=True, exist_ok=True)
        return pw.chromium.launch_persistent_context(str(c.profil_dir), headless=True, args=[f"--host-resolver-rules=MAP *.pracuj.pl 127.0.0.1:{serwer}, MAP *.firma-testowa.pl 127.0.0.1:{serwer}"])
    zostalo = {}

    def czekaj(ctx):
        zostalo["pola"] = ctx.pages[-1].evaluate("() => Object.fromEntries([...document.querySelectorAll('input, textarea')].map(e => [e.name, e.type === 'file' ? (e.files[0] || {}).name : e.value]))")
    monkeypatch.setattr(formularz, "otworz_kontekst", kontekst)
    monkeypatch.setattr(formularz, "_czekaj_na_zamkniecie", czekaj)
    pdf = tmp_path / NAZWA
    pdf.write_bytes(b"%PDF-1.4 moje cv")
    Portal.odebrane, Portal.pliki, Portal.konto, Portal.dziekuje, Portal.skrot, Portal.bez_usuwania, Portal.otwiera, Portal.wgrania = [], ["20r.pdf"], "moje@konto.pl", True, 99, False, "onclick", 0

    def zrob(strona, konto="moje@konto.pl", wiadomosc=WIADOMOSC, odpowiedzi=None, **portal):
        Portal.strona = strona
        for a, b in portal.items():
            setattr(Portal, a, b)
        wyniki, odp = [], odpowiedzi or {}
        k = Kontekst(dane=DANE | {"wymiar": "do pełnego etatu"}, wiadomosc=wiadomosc, odpowiedzi=odp, znane=set(odp), master=MasterCV(KATALOG / "master_cv.example.yaml"), pracuj=True, konto=konto)
        formularz.wyslij_formularzem(cfg, "http://www.pracuj.pl/aplikuj/staz,oferta,1", k, pdf, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
        return wyniki[0], [x.decode("utf-8", "replace") for x in Portal.odebrane], zostalo.get("pola", {})
    return zrob


def pole(cialo, nazwa):
    m = re.search(r'name="' + re.escape(nazwa) + r'"\r\n\r\n(.*?)\r\n-', cialo, re.S)
    return m[1].replace("\r\n", "\n") if m else None


CV_KONTA = ["20r.pdf", "CV_Jan_Przykladowy_PL.pdf", "CV_Jan_Przykladowy.pdf"]        # nazwa CV z konta może zaczynać się tak samo jak nazwa CV pod ofertę


@pytest.mark.parametrize("cv_konta", CV_KONTA)
@pytest.mark.parametrize("strona", ["wlasny", "opcjonalny"])
def test_formularz_pracuj_wysyla_cv_z_podgladu(wyslij, strona, cv_konta):
    w, odebrane, _ = wyslij(strona, pliki=[cv_konta])
    assert w.stan == "wyslana" and len(odebrane) == 1, w.opis
    t = odebrane[0]
    assert pole(t, "nazwa_cv") == NAZWA and "moje cv" in t and cv_konta not in t
    assert pole(t, "phoneNumber") == "000000000" and pole(t, "email") == "moje@konto.pl" and pole(t, "optionalMessage") == "1" and pole(t, "message") == WIADOMOSC
    assert 'name="consents"' in t and re.search(r'name="otherFilesChooseFileFromDriveInput"; filename=""', t)     # zgody zaznaczone, dodatkowe załączniki puste


def test_skrocona_nazwa_cv(wyslij):
    """Portal może uciąć długą nazwę. Liczy się wtedy to, co widać z nazwy firmy, bo „CV_Imię_Nazwisko” ma też CV z konta."""
    w, odebrane, _ = wyslij("wlasny", pliki=["CV_Jan_Przykladowy_Pracuj_2026.pdf"], skrot=23)
    assert w.stan == "wyslana" and pole(odebrane[0], "nazwa_cv") == NAZWA, w.opis
    kto, nazwa = "Jan Przykładowy", "CV_Jan_Przykladowy_Fundacja_Demo.pdf"
    for napis, jest in [(nazwa + " 25.12.2026", True), ("CV_Jan_Przykladowy_Fundacja_D….pdf", True), ("CV_Jan_Przykladowy_Fund...", True), ("CV_Jan_Przykladowy_...", False), ("CV_Jan_Przyk…", False),
                        ("CV_Jan_Przykladowy_PL.pdf 23.10.2026", False), ("CV_Jan_Przykladowy.pdf", False), ("CV_Jan_Przykladowy_Fun_2025...", False)]:
        assert ten_plik(napis, nazwa, kto) is jest, napis


def test_erecruiter_wysyla_cv_z_podgladu(wyslij):
    w, odebrane, _ = wyslij("erecruiter")
    assert w.stan == "pytania" and odebrane == [] and [p["tresc"] for p in w.pytania] == ["Proszę określić swoją znajomość programu MS Excel"]
    assert w.pytania[0]["opcje"] == ["Brak", "Podstawowa", "Zaawansowana"]
    w, odebrane, _ = wyslij("erecruiter", odpowiedzi={w.pytania[0]["klucz"]: "Podstawowa"}, pliki=["20r.pdf", "CV_Jan_Przykladowy_PL.pdf", NAZWA], wgrania=0)
    assert w.stan == "wyslana" and len(odebrane) == 1 and Portal.wgrania == 1, w.opis                  # plik o tej samej nazwie został z wcześniejszej próby, więc też jest wymieniony
    t = odebrane[0]
    assert t.endswith("|PLIKI:" + NAZWA)
    oczekiwane = {"ctl33$tbMail": "moje@konto.pl", "ctl33$tbCellPhone": "000000000", "ctl47$lstCountries": "Polska", "ctl47$lstRegions": "mazowieckie", "ctl47$tbCity": "Warszawa", "ctl88$dlstOptions": "C2 - Proficient",
                  "ctl89$lstOptions$1": "Podstawowa", "ctl90$lstOptions$0": "1 etat", "ctl104$ddAvailability": "natychmiast", "ctl00$cbxConsent": "on", "ctl01$cbxConsent": "on", "ctl75$dlstEducationLevels": "wybierz"}
    assert {n: pole(t, n) for n in oczekiwane} == oczekiwane


def test_podziekowanie_z_naglowka_nie_jest_potwierdzeniem(wyslij):
    """Formularz wita słowami „Dziękujemy za aplikację”. Gdy strona zwraca błąd, status nie może przejść na „Wysłana”."""
    w, _, _ = wyslij("erecruiter", odpowiedzi={"prosze okreslic swoja znajomosc programu ms excel": "Podstawowa"}, dziekuje=False)
    assert w.stan == "reczne" and "błąd" in w.opis


def test_inne_konto_pyta_przed_wyslaniem(wyslij):
    w, odebrane, _ = wyslij("wlasny", konto="skrzynka@aplikacji.pl")
    assert w.stan == "pytania" and odebrane == [] and "moje@konto.pl" in w.pytania[0]["tresc"] and "skrzynka@aplikacji.pl" in w.pytania[0]["tresc"]
    w, odebrane, _ = wyslij("wlasny", konto="skrzynka@aplikacji.pl", odpowiedzi={w.pytania[0]["klucz"]: "tak"})
    assert w.stan == "wyslana" and len(odebrane) == 1


def test_za_dluga_wiadomosc_nie_jest_ucinana(wyslij):
    w, odebrane, _ = wyslij("wlasny", wiadomosc="Dzień dobry. " * 60)
    assert w.stan == "przerwane" and "500" in w.opis and odebrane == []


def test_formularz_firmy_wypelnia_ale_nie_wysyla(wyslij):
    w, odebrane, pola = wyslij("firma")
    assert w.stan == "reczne" and w.opis.startswith("Firma zbiera aplikacje na swojej stronie") and "Why us?" in w.opis and odebrane == []
    assert pola == {"fn": "Jan", "em": DANE["email"], "ph": DANE["telefon"], "cv": NAZWA, "why": ""}
