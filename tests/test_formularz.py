"""Formularze sprawdzane w prawdziwej przeglądarce na lokalnych stronach testowych."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import KATALOG
from app.mastercv import MasterCV
from app.submit.formularz import wypelnij_strone
from app.submit.pola import Kontekst, Pole, decyduj

DANE = {"imie": "Jan", "nazwisko": "Przykładowy", "email": "jan.przykladowy@example.com", "telefon": "+48 000 000 000", "miasto": "Warszawa", "kraj": "Polska",
        "linkedin": "https://www.linkedin.com/in/example", "github": "https://github.com/JanP", "dostepnosc": "od zaraz"}


def kontekst(**kw):
    d = dict(dane=DANE, wiadomosc="Dzień dobry, to moja wiadomość.", odpowiedzi={}, znane=set(), master=MasterCV(KATALOG / "master_cv.example.yaml"), jezyk="pl")
    d.update(kw)
    return Kontekst(**d)


# --- Decyzje dla pojedynczych pól ---
@pytest.mark.parametrize("pole,oczekiwane", [
    (dict(typ="text", opis="Imię *"), "Jan"), (dict(typ="text", opis="Nazwisko"), "Przykładowy"), (dict(typ="text", opis="Imię i nazwisko"), "Jan Przykładowy"),
    (dict(typ="email", opis="Adres e-mail"), "jan.przykladowy@example.com"), (dict(typ="tel", opis="Numer telefonu"), "+48 000 000 000"), (dict(typ="text", opis="First name"), "Jan"),
    (dict(typ="text", opis="Profil LinkedIn"), DANE["linkedin"]), (dict(typ="textarea", opis="Wiadomość do pracodawcy"), "Dzień dobry, to moja wiadomość."),
    (dict(typ="select", opis="Poziom języka angielskiego", opcje=["A2", "B1", "B2", "C1", "C2"]), "C2"), (dict(typ="select", opis="Znajomość języka niemieckiego", opcje=["brak", "podstawowa", "średniozaawansowana", "biegła"]), "średniozaawansowana"),
    (dict(typ="radio", opis="Ile lat doświadczenia masz we wsparciu IT?", opcje=["brak doświadczenia", "do 1 roku", "1-2 lata", "powyżej 2 lat"]), "1-2 lata"),
    (dict(typ="radio", opis="Doświadczenie w testowaniu oprogramowania", opcje=["Brak doświadczenia", "Do roku", "1-3 lata"]), ""),
    (dict(typ="select", opis="Od kiedy możesz zacząć?", opcje=["od zaraz", "za miesiąc"]), "od zaraz"),
])
def test_znane_pola(pole, oczekiwane):
    d = decyduj(Pole(nr=0, wymagane=True, **pole), kontekst())
    if oczekiwane:
        assert (d.rodzaj, d.wartosc) == ("wartosc", oczekiwane)
    else:
        assert "brak" not in d.wartosc.lower()


@pytest.mark.parametrize("opis,przyjmuje,rodzaj", [
    ("Upload profile image", "", "pomin"), ("Twoje zdjęcie", "", "pomin"), ("Attachment", "image/png, image/jpeg", "pomin"), ("Attachment", ".jpg,.png", "pomin"),
    ("Resume", ".pdf,.doc,.docx", "plik"), ("CV (image or PDF)", "image/*,.pdf", "plik"), ("Załącz plik", "", "plik"),
])
def test_cv_nie_trafia_do_pola_na_zdjecie(opis, przyjmuje, rodzaj):
    assert decyduj(Pole(nr=0, typ="file", opis=opis, podpowiedz=przyjmuje), kontekst()).rodzaj == rodzaj


@pytest.mark.parametrize("pole,rodzaj,wartosc", [
    (dict(typ="file", opis="Choose a file or drop it here", grupa="Resume"), "plik", ""), (dict(typ="file", opis="Wybierz plik", grupa="Zdjęcie"), "pomin", ""),
    (dict(typ="file", opis="Choose a file or drop it here", grupa="Choose an option to autocomplete your application."), "pomin", ""),
    (dict(typ="file", opis="CV", grupa="Zdjęcie"), "plik", ""),                                     # własny podpis pola jest ważniejszy niż tekst nad nim
    (dict(typ="textarea", opis="Let the company know about your interest working there", grupa="Message to the Hiring Team"), "wartosc", "Dzień dobry, to moja wiadomość."),
    (dict(typ="textarea", opis="Why do you want to work here?", grupa="Message to the Hiring Team"), "pytanie", ""),
    (dict(typ="tel", opis="Phone number", podpowiedz="kierunkowy +48"), "wartosc", "000000000"), (dict(typ="tel", opis="Phone number", podpowiedz="kierunkowy +1"), "pytanie", ""),
    (dict(typ="text", opis="Facebook"), "pomin", ""), (dict(typ="text", opis="X (fka Twitter)"), "pomin", ""), (dict(typ="text", opis="Website"), "wartosc", DANE["github"]),
    (dict(typ="wybor", opis="Country code *", wartosc="+48", wymagane=True), "pomin", ""), (dict(typ="wybor", opis="How did you hear about us? *", wymagane=True), "pytanie", ""),
])
def test_formularz_z_komponentow(pole, rodzaj, wartosc):
    d = decyduj(Pole(nr=0, **pole), kontekst())
    assert (d.rodzaj, d.wartosc) == (rodzaj, wartosc)


@pytest.mark.parametrize("opis,typ,opcje", [
    ("Oczekiwania finansowe brutto", "text", []), ("Czy posiadasz orzeczenie o niepełnosprawności?", "radio", ["Tak", "Nie"]), ("Obywatelstwo", "text", []), ("Data urodzenia", "date", []),
    ("Dlaczego chcesz u nas pracować?", "textarea", []), ("Doświadczenie w spawaniu", "select", ["brak doświadczenia", "do 1 roku", "1-2 lata"]), ("Czy masz pozwolenie na pracę?", "radio", ["Tak", "Nie"]),
])
def test_o_to_zawsze_pyta(opis, typ, opcje):
    assert decyduj(Pole(nr=0, typ=typ, opis=opis, opcje=opcje, wymagane=True), kontekst()).rodzaj == "pytanie"
    assert decyduj(Pole(nr=0, typ=typ, opis=opis, opcje=opcje, wymagane=False), kontekst()).rodzaj == "pytanie"


def test_zgody():
    f = lambda t, w: decyduj(Pole(nr=0, typ="checkbox", opis=t, wymagane=w), kontekst()).rodzaj
    assert f("Wyrażam zgodę na przetwarzanie danych w celu tej rekrutacji", True) == "zaznacz"
    # Zgody rekrutacyjne zaznacza wszystkie, także nieobowiązkowe i ucięte
    for t in ("Wyrażam zgodę na udział w przyszłych rekrutacjach", "Wyrażam zgodę na przetwarzanie przez Zakłady Omega sp. z o.o., Omega Kutno sp. z o.o. z s...", "Zgadzam się na udostępnienie danych spółkom z grupy kapitałowej",
              "Zapoznałem się z klauzulą informacyjną", "Oświadczam, że zapoznałem się z polityką prywatności", "I have read and accept the privacy notice", "I agree to be considered for future positions", "Akceptuję regulamin"):
        assert f(t, False) == "zaznacz" and f(t, True) == "zaznacz", t
    assert f("Chcę otrzymywać newsletter i oferty handlowe partnerów", False) == "pomin" and f("Zgoda na marketing", True) == "pytanie"
    # Stwierdzenia o Tobie to nie zgody
    for t in ("Oświadczam, że posiadam status studenta", "Oświadczam, że nie byłem karany", "Posiadam orzeczenie o niepełnosprawności i wyrażam zgodę na przetwarzanie danych o zdrowiu", "I am a current employee", "I have a valid work permit",
              "Jestem obecnie pracownikiem firmy"):
        assert f(t, False) == "pytanie" and f(t, True) == "pytanie", t


def test_zgody_wedlug_ustawien():
    f = lambda t, z, w=False: decyduj(Pole(nr=0, typ="checkbox", opis=t, wymagane=w), kontekst(zgody=z)).rodzaj
    przyszle, ta, reklamy = "Wyrażam zgodę na przyszłe rekrutacje", "Wyrażam zgodę na przetwarzanie danych w celu rekrutacji", "Zgoda na newsletter"
    assert [f(przyszle, "wymagane"), f(ta, "wymagane"), f(przyszle, "wymagane", True), f(reklamy, "wszystkie")] == ["pomin", "zaznacz", "zaznacz", "zaznacz"]


def test_twoja_odpowiedz_ma_pierwszenstwo():
    p = Pole(nr=0, typ="text", opis="Oczekiwania finansowe *", wymagane=True)
    d = decyduj(p, kontekst(odpowiedzi={p.klucz: "35 zł/h"}))
    assert (d.rodzaj, d.wartosc) == ("wartosc", "35 zł/h")


# --- Całe formularze ---
_PROSTY = """<form id=f onsubmit="event.preventDefault(); const d=new FormData(this); fetch('/odbior',{method:'POST',body:d}).then(()=>{document.body.innerHTML='<h1>%s</h1>'})">
<label>Imię *<input name=imie required></label><label>Nazwisko *<input name=nazwisko required></label><label>E-mail *<input type=email name=email required></label>
<label>Telefon<input type=tel name=tel></label><label>CV *<input type=file name=cv required></label><label>Wiadomość do pracodawcy<textarea name=msg></textarea></label>
<label><input type=checkbox name=rodo required> Wyrażam zgodę na przetwarzanie danych w tej rekrutacji *</label>
<label><input type=checkbox name=przyszle> Zgoda na przyszłe rekrutacje</label>%s<button>Wyślij aplikację</button></form>"""
OK = "Dziękujemy za przesłanie aplikacji"
STRONY = {
    "/prosty": '<div id=c>Cookies <button type=button onclick="window.zgoda=1">Akceptuj wszystkie</button><button type=button onclick="this.parentNode.remove()">Odrzuć wszystkie</button></div>' + _PROSTY % (OK, ""),
    "/pytanie": _PROSTY % (OK, "<label>Oczekiwania finansowe *<input name=kasa required></label>"),
    "/captcha": _PROSTY % (OK, '<iframe src="/recaptcha/api2/anchor" width=300 height=80></iframe>'),
    "/logowanie": "<form><label>Hasło<input type=password></label><button>Zaloguj</button></form>",
    "/bez-cv": '<form onsubmit="event.preventDefault();fetch(\'/odbior\',{method:\'POST\',body:new FormData(this)})"><label>Imię<input name=imie></label><button>Aplikuj</button></form>',
    "/cisza": _PROSTY % ("Strona główna", ""),
    "/kroki": """<form onsubmit="event.preventDefault();const d=new FormData(this);fetch('/odbior',{method:'POST',body:d}).then(()=>{document.body.innerHTML='Your application was sent'})">
      <div id=k1><label>First name *<input name=imie required></label><label>Resume<input type=file name=cv></label><button type=button onclick="k1.hidden=true;k2.hidden=false">Next</button></div>
      <div id=k2 hidden><p>Years of Python experience *</p><label><input type=radio name=lata value=0 required>No experience</label><label><input type=radio name=lata value=1>Less than 1 year</label><label><input type=radio name=lata value=2>1-2 years</label><button>Submit application</button></div></form>""",
}


class Strona(BaseHTTPRequestHandler):
    odebrane: list[bytes] = []

    def do_GET(self):
        t = STRONY.get(self.path, "<p>recaptcha</p>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<!doctype html><html><body>{t}</body></html>".encode())

    def do_POST(self):
        Strona.odebrane.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def przegladarka():
    from playwright.sync_api import sync_playwright
    s = ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        b = None
        for kanal in ("chrome", "msedge", None):
            try:
                b = pw.chromium.launch(channel=kanal)
                break
            except Exception:
                continue
        yield b, f"http://127.0.0.1:{s.server_port}"
        b.close()
    s.shutdown()


@pytest.fixture
def uruchom(przegladarka, tmp_path):
    b, adres = przegladarka
    pdf = tmp_path / "CV_Jan_Przykladowy_Test.pdf"
    pdf.write_bytes(b"%PDF-1.4 moje cv")
    strony = []

    def zrob(sciezka, auto=True, czekaj=2, **kw):
        Strona.odebrane.clear()
        s = b.new_page()
        strony.append(s)
        s.goto(adres + sciezka)
        zgody = []
        w = wypelnij_strone(s, kontekst(**kw), pdf, auto=auto, przed_wyslaniem=lambda: zgody.append(1), czekaj=czekaj)
        return w, s, [x.decode("utf-8", "replace") for x in Strona.odebrane], zgody
    yield zrob
    for s in strony:
        s.close()


def test_prosty_formularz_wysyla_raz(uruchom):
    w, s, odebrane, zgody = uruchom("/prosty")
    assert w.stan == "wyslana" and len(odebrane) == 1 and len(zgody) == 1
    t = odebrane[0]
    assert "CV_Jan_Przykladowy_Test.pdf" in t and "moje cv" in t and "Jan" in t and "to moja wiadomość" in t
    assert 'name="rodo"' in t and 'name="przyszle"' in t          # zgody zaznaczone, także na przyszłe rekrutacje
    assert s.evaluate("window.zgoda") is None                       # baner cookies: odrzucone, nie zaakceptowane


def test_nieznane_pytanie_zatrzymuje_wysylke(uruchom):
    w, _, odebrane, zgody = uruchom("/pytanie")
    assert w.stan == "pytania" and odebrane == [] and zgody == []
    assert w.pytania == [{"klucz": "oczekiwania finansowe", "tresc": "Oczekiwania finansowe", "typ": "tekst", "opcje": [], "wymagane": True}]
    w, _, odebrane, _ = uruchom("/pytanie", odpowiedzi={"oczekiwania finansowe": "35 zł/h"}, znane={"oczekiwania finansowe"})
    assert w.stan == "wyslana" and "35 zł/h" in odebrane[0]


@pytest.mark.parametrize("sciezka,slowo", [("/captcha", "CAPTCHA"), ("/logowanie", "zalogowania"), ("/bez-cv", "CV_Jan_Przykladowy_Test.pdf")])
def test_oddaje_sterowanie(uruchom, sciezka, slowo):
    w, _, odebrane, zgody = uruchom(sciezka)
    assert w.stan == ("reczne" if sciezka == "/bez-cv" else "przegladarka") and slowo in w.opis and odebrane == [] and zgody == []


def test_brak_potwierdzenia_to_wynik_niepewny(uruchom):
    w, _, odebrane, _ = uruchom("/cisza")
    assert w.stan == "niepewna" and len(odebrane) == 1


def test_formularz_w_krokach_i_doswiadczenie(uruchom):
    w, _, odebrane, _ = uruchom("/kroki", jezyk="en")
    assert w.stan == "wyslana" and len(odebrane) == 1
    assert '\r\n\r\n1\r\n' in odebrane[0]                             # „Less than 1 year”, nigdy „No experience”


def test_tryb_pomocy_nigdy_nie_klika_wyslij(uruchom):
    w, s, odebrane, zgody = uruchom("/pytanie", auto=False)
    assert w.stan == "reczne" and "Oczekiwania finansowe" in w.opis and odebrane == [] and zgody == []
    assert s.locator("input[name=imie]").input_value() == "Jan"
