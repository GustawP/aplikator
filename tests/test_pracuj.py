"""Wysyłka na Pracuj.pl od otwarcia okna do wyniku, na lokalnej kopii strony: przekierowanie do logowania i baner cookies,
który wchodzi z opóźnieniem, zasłania stronę i nie ma przycisku „Odrzuć”. Budowa strony odwzorowana z oryginału."""
import os
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import KATALOG
from app.mastercv import MasterCV
from app.pobieranie import BLOKADA_PROFILU
from app.submit import formularz, wysylka
from app.submit.pola import Kontekst

from test_formularz import DANE

ADRES = "http://www.pracuj.pl/aplikuj/staz,oferta,1005"

# Pierwszy ekran banera ma tylko „Akceptuj wszystkie” i „Dostosuj”, a zapis wyboru przeładowuje stronę
BANER = """<script>
if (!document.cookie.includes('zgody=')) setTimeout(() => {
  const d = document.createElement('dialog');
  d.innerHTML = '<p>Cenimy Twoją prywatność. Pliki cookies…</p><button type=button id=wsz>Akceptuj wszystkie</button><button type=button id=dost>Dostosuj</button>';
  document.body.append(d); d.showModal();
  const zapisz = () => { document.cookie = 'zgody=' + ([...d.querySelectorAll('input:checked:not(:disabled)')].map(e => e.name).join('.') || 'brak') + ';path=/'; location.reload(); };
  d.querySelector('#wsz').onclick = () => { document.cookie = 'zgody=wszystkie;path=/'; location.reload(); };
  const dost = d.querySelector('#dost');
  if (window.bezWyboru) dost.remove(); else dost.onclick = () => {
    d.innerHTML = '<p>Ustaw preferencje odnośnie cookies.</p><label><input type=checkbox role=switch checked disabled name=niezbedne>Funkcjonowanie serwisu</label>' +
      '<label><input type=checkbox role=switch checked name=reklama>Reklama</label><label><input type=checkbox role=switch name=media>Media</label><button type=button id=wsz2>Akceptuj wszystkie</button><button type=button id=zap>Zapisz wybór</button>';
    d.querySelector('#zap').onclick = zapisz;
  };
}, %d);
</script>"""
LOGOWANIE = "<title>Logowanie | Pracuj.pl</title><h1>Żeby aplikować na to ogłoszenie, podaj adres e-mail</h1><form onsubmit=\"event.preventDefault();fetch('/krok',{method:'POST',body:new FormData(this)})\"><label>Adres e-mail<input type=email name=email required></label><button>Dalej</button></form><button>Kontynuuj z Google</button><button>Kontynuuj z Facebook</button>"
FORMULARZ = """<h1>Aplikujesz na: Staż</h1><form onsubmit="event.preventDefault();fetch('/odbior',{method:'POST',body:new FormData(this)}).then(()=>{document.body.innerHTML='<p>Twoja aplikacja została wysłana</p>'})">
<label>Imię *<input name=imie required></label><label>Nazwisko *<input name=nazwisko required></label><label>Telefon<input type=tel name=telefon></label>
<label>Dodaj CV *<input type=file name=cv required onchange="nazwa.textContent=this.files[0].name"></label><p id=nazwa></p>%s
<label><input type=checkbox name=rodo required>Wyrażam zgodę na przetwarzanie danych w celu tej rekrutacji *</label><button>Aplikuj</button></form>"""


class Pracuj(BaseHTTPRequestHandler):
    odebrane: list[tuple[str, str, bytes]] = []
    zalogowany = True
    dodatek = ""
    opoznienie = 900
    przed = ""

    def do_GET(self):
        host = self.headers["Host"]
        if host.startswith("www.pracuj.pl") and self.path.startswith("/aplikuj") and not Pracuj.zalogowany:
            self.send_response(302)
            self.send_header("Location", "http://login.pracuj.pl/?oid=1005")
            self.end_headers()
            return
        tresc = LOGOWANIE if host.startswith("login.") else FORMULARZ % Pracuj.dodatek
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<!doctype html><html><body>{Pracuj.przed}{tresc}{BANER % Pracuj.opoznienie}</body></html>".encode())

    def do_POST(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        Pracuj.odebrane.append((self.path, c["zgody"].value if "zgody" in c else "", self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def serwer():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Pracuj)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port
    s.shutdown()


@pytest.fixture
def wyslij(serwer, cfg, tmp_path, monkeypatch):
    """Prawdziwe wyslij_formularzem w Chromium bez okna, z pracuj.pl skierowanym na lokalny serwer."""
    def kontekst(pw, c, widoczna):
        c.profil_dir.mkdir(parents=True, exist_ok=True)
        ctx = pw.chromium.launch_persistent_context(str(c.profil_dir), headless=True, locale="pl-PL", args=[f"--host-resolver-rules=MAP *.pracuj.pl 127.0.0.1:{serwer}"])
        if hak:
            hak[0](ctx)
        return ctx
    hak: list = []
    monkeypatch.setattr(formularz, "otworz_kontekst", kontekst)
    monkeypatch.setattr(formularz, "_czekaj_na_zamkniecie", lambda ctx: None)
    Pracuj.odebrane.clear()
    Pracuj.zalogowany, Pracuj.dodatek, Pracuj.opoznienie, Pracuj.przed = True, "", 900, ""
    pdf = tmp_path / "CV_Jan_Przykladowy_Test.pdf"
    pdf.write_bytes(b"%PDF-1.4 moje cv")

    def zrob(po_otwarciu=None, **kw):
        hak[:] = [po_otwarciu] if po_otwarciu else []
        for k, v in kw.items():
            setattr(Pracuj, k, v)
        wyniki = []
        k = Kontekst(dane=DANE, wiadomosc="Dzień dobry", odpowiedzi={}, znane=set(), master=MasterCV(KATALOG / "master_cv.example.yaml"))
        formularz.wyslij_formularzem(cfg, ADRES, k, pdf, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
        assert len(wyniki) == 1 and not BLOKADA_PROFILU.locked()
        return wyniki[0], [x for x in Pracuj.odebrane if x[0] == "/odbior"]
    return zrob


def test_bez_logowania_prosi_o_logowanie(wyslij):
    """Program nie może wpisywać e-maila ani klikać „Dalej” pod banerem."""
    w, odebrane = wyslij(zalogowany=False)
    assert w.stan == "przegladarka" and "zalogowania" in w.opis and odebrane == [] and Pracuj.odebrane == []


def test_wysyla_raz_mimo_banera(wyslij, cfg):
    w, odebrane = wyslij()
    assert w.stan == "wyslana" and len(odebrane) == 1
    _, zgody, cialo = odebrane[0]
    assert zgody == "brak"                                                   # z banera zostały tylko niezbędne cookies
    assert b"CV_Jan_Przykladowy_Test.pdf" in cialo and b"moje cv" in cialo and "Jan".encode() in cialo and b'name="rodo"' in cialo
    opis = next((cfg.dane_dir / "formularze").glob("*.json")).read_text(encoding="utf-8")
    assert "Dodaj CV" in opis and "Przykładowy" not in opis and "000 000" not in opis      # budowa formularza bez Twoich danych


def test_baner_ktory_spoznil_sie_na_wypelnianie(wyslij):
    """Baner wchodzi dopiero po wypełnieniu pól, a jego zapis czyści formularz: wypełniamy od nowa i wysyłamy raz."""
    w, odebrane = wyslij(opoznienie=6200)
    assert w.stan == "wyslana" and len(odebrane) == 1 and b"moje cv" in odebrane[0][2], w.opis


def test_banera_bez_wyboru_nie_akceptuje(wyslij):
    w, odebrane = wyslij(przed="<script>window.bezWyboru = 1</script>")
    assert w.stan == "reczne" and "nie da się w nim odmówić" in w.opis and odebrane == []


def test_stare_cv_z_profilu_zatrzymuje_wysylke(wyslij):
    w, odebrane = wyslij(dodatek="<p>Twoje dokumenty: Przykładowy CV stare 2024.pdf</p>")
    assert w.stan == "reczne" and "stare 2024.pdf" in w.opis and odebrane == []


def test_zamkniete_okno_to_nie_blad(wyslij):
    def zamknij(ctx):
        ctx.on("page", lambda s: s.on("domcontentloaded", lambda _: s.close() if s.url.startswith("http") else None))
    w, odebrane = wyslij(po_otwarciu=zamknij)
    assert w.stan == "przerwane" and "Nic nie zostało wysłane" in w.opis and odebrane == []


# --- logowanie ---
def test_okno_do_potwierdzen_jest_zwyklym_chrome(cfg, monkeypatch):
    """Potwierdzenie robi człowiek w zwykłym oknie, bez sterowania z programu."""
    polecenia, w_trakcie = [], []

    class Proces:
        def __init__(self, p):
            polecenia.append(p)

        def poll(self):
            w_trakcie.append((formularz.OKNO["otwarte"], BLOKADA_PROFILU.locked()))
            return 0
    monkeypatch.setattr(formularz, "program_przegladarki", lambda: "chrome.exe")
    monkeypatch.setattr(formularz.subprocess, "Popen", Proces)
    formularz.otworz_okno(cfg, "https://www.pracuj.pl/konto")
    [p] = polecenia
    assert p[0] == "chrome.exe" and f"--user-data-dir={cfg.profil_dir}" in p and p[-1] == "https://www.pracuj.pl/konto"
    assert not any("automation" in x or "remote-debugging" in x for x in p)
    assert "--disable-extensions" in p                                       # dodatek z pracą w tle trzymałby profil po zamknięciu okna
    assert w_trakcie == [(True, True)] and formularz.OKNO["otwarte"] is False and not BLOKADA_PROFILU.locked()


def test_wyslij_przy_otwartym_oknie_logowania(cfg, monkeypatch):
    monkeypatch.setitem(formularz.OKNO, "otwarte", True)
    wyniki = []
    formularz.wyslij_formularzem(cfg, ADRES, None, None, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
    assert wyniki[0].stan == "przerwane" and "Zamknij je całe" in wyniki[0].opis


def test_okno_ktore_zostalo_po_restarcie(cfg, monkeypatch):
    """Okno sprzed restartu trzyma profil. Bez sprawdzenia „Wyślij” otwierałoby w nim tylko „about:blank”."""
    from app import pobieranie
    uruchomione = []

    class Playwright:
        class chromium:
            @staticmethod
            def launch_persistent_context(*a, **kw):
                uruchomione.append(kw["channel"])
                raise RuntimeError("Target page, context or browser has been closed")
    cfg.profil_dir.mkdir(parents=True, exist_ok=True)
    blokada = cfg.profil_dir / "SingletonLock"
    blokada.symlink_to(f"komputer-{os.getpid()}")
    monkeypatch.setattr(pobieranie, "czekaj_na_profil", lambda c, s: not pobieranie.profil_zajety(c))
    assert pobieranie.profil_zajety(cfg) and formularz.stan_okna(cfg) == "otwarte"
    wyniki = []
    formularz.wyslij_formularzem(cfg, ADRES, None, None, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
    assert [w.stan for w in wyniki] == ["przerwane"] and "ze wszystkimi kartami" in wyniki[0].opis and uruchomione == [] and not BLOKADA_PROFILU.locked()
    blokada.unlink()
    blokada.symlink_to("komputer-99999999")                                  # po awarii zostaje dowiązanie do procesu, którego już nie ma
    assert not pobieranie.profil_zajety(cfg) and formularz.stan_okna(cfg) == ""
    with pytest.raises(pobieranie.BladPobierania, match="Przeglądarka się nie uruchomiła"):
        pobieranie.otworz_kontekst(Playwright, cfg, True)
    assert uruchomione == ["chrome"]                                         # awaria Chrome to nie powód, żeby otwierać Edge
    monkeypatch.setattr(formularz, "otworz_kontekst", lambda pw, c, widoczna: pobieranie.otworz_kontekst(Playwright, c, widoczna))
    formularz.wyslij_formularzem(cfg, ADRES, None, None, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
    assert wyniki[1].stan == "blad" and wyniki[1].opis.startswith("Przeglądarka się nie uruchomiła") and "Nic nie zostało wysłane" in wyniki[1].opis


def test_szukanie_przy_otwartym_oknie_nie_czeka_przy_kazdej_stronie(cfg, monkeypatch):
    from app import pobieranie
    proby = []

    def zajety(*a, **kw):
        proby.append(1)
        raise pobieranie.ProfilZajety("Otwarte jest okno Chrome należące do aplikacji")
    monkeypatch.setattr(pobieranie, "otworz_kontekst", zajety)
    with pobieranie.Pobieracz(cfg, bez_przerw=True) as p:
        start = time.monotonic()
        for _ in range(3):
            with pytest.raises(pobieranie.ProfilZajety):
                p.tekst("https://www.pracuj.pl/praca", przegladarka="tak")
            assert not BLOKADA_PROFILU.locked()                              # „Wyślij” nie czeka na koniec szukania
        assert proby == [1] and time.monotonic() - start < 20


def test_wyslij_ma_pierwszenstwo_przed_szukaniem(cfg, monkeypatch):
    """Szukanie potrafi trzymać przeglądarkę przez wiele minut. Kliknięcie dostaje ją po bieżącej stronie, a szukanie wraca do niej później."""
    from app import pobieranie
    kolejnosc, otwarte = [], threading.Event()

    class Strona:
        url = "about:blank"

        def goto(self, u, **kw):
            kolejnosc.append(u.rsplit("/", 1)[1])
            otwarte.set()
            time.sleep(0.2)

        def wait_for_timeout(self, ms): pass

        def content(self): return "<html><body>" + "oferta " * 200 + "</body></html>"
    monkeypatch.setattr(pobieranie, "otworz_kontekst", lambda *a, **kw: kolejnosc.append("start") or object())
    monkeypatch.setattr(pobieranie, "czysta_strona", lambda c: Strona())
    monkeypatch.setattr(pobieranie, "zamknij_kontekst", lambda c: kolejnosc.append("oddaje"))

    def szukaj():
        with pobieranie.Pobieracz(cfg, bez_przerw=True) as p:
            for i in range(1, 9):
                p.tekst(f"https://www.pracuj.pl/{i}", przegladarka="tak")
    w = threading.Thread(target=szukaj)
    w.start()
    assert otwarte.wait(10) and pobieranie.SZUKANIE_MA_PROFIL.is_set()
    assert pobieranie.wez_profil(10)
    kolejnosc.append("wysylka")
    time.sleep(1.5)
    assert not pobieranie.SZUKANIE_MA_PROFIL.is_set() and kolejnosc[-1] == "wysylka"    # szukanie czeka, aż skończę
    BLOKADA_PROFILU.release()
    w.join(20)
    i = kolejnosc.index("wysylka")
    assert kolejnosc[0] == "start" and kolejnosc[i - 1:i + 2] == ["oddaje", "wysylka", "start"] and kolejnosc[-2:] == ["8", "oddaje"]
    assert [x for x in kolejnosc if x.isdigit()] == list("12345678") and not BLOKADA_PROFILU.locked()                 # żadna strona nie przepadła


def test_blokada_profilu_na_windowsie(cfg, monkeypatch):
    from app import pobieranie
    monkeypatch.setattr(pobieranie.sys, "platform", "win32")
    cfg.profil_dir.mkdir(parents=True, exist_ok=True)
    assert not pobieranie.profil_zajety(cfg)
    (cfg.profil_dir / "lockfile").write_bytes(b"")
    assert not pobieranie.profil_zajety(cfg)                                 # plik jest, ale nikt go nie trzyma

    def zajety(sciezka, tryb):
        raise PermissionError(13, "Plik jest używany przez inny proces")
    monkeypatch.setattr(pobieranie, "open", zajety, raising=False)
    assert pobieranie.profil_zajety(cfg)


def test_okno_logowania_czeka_na_zwolnienie_profilu(cfg, monkeypatch):
    """Nowy proces Chrome, który tylko dołożył kartę do otwartego okna, kończy się od razu. Aplikacja czeka na tamto okno."""
    stany = [True, True, False]
    monkeypatch.setattr(formularz, "program_przegladarki", lambda: "chrome.exe")
    monkeypatch.setattr(formularz.subprocess, "Popen", lambda p: type("P", (), {"poll": lambda s: 0})())
    monkeypatch.setattr(formularz, "profil_zajety", lambda c: stany.pop(0))
    monkeypatch.setattr(formularz.time, "sleep", lambda s: None)
    formularz.otworz_okno(cfg, "https://pl.jooble.org/")
    assert stany == [] and not formularz.OKNO["otwarte"]


def test_zajete_okno_nie_robi_bledu(cfg, monkeypatch):
    """Otwarte okno poprzedniego formularza albo trwające szukanie: oferta wraca na listę, a nie do „Błędu”."""
    monkeypatch.setattr(formularz, "wez_profil", lambda: False)
    wyniki = []
    formularz.wyslij_formularzem(cfg, ADRES, None, None, auto=True, przed_wyslaniem=lambda: None, po_wyniku=wyniki.append)
    assert wyniki[0].stan == "przerwane" and "Nic nie zostało wysłane" in wyniki[0].opis


CLOUDFLARE = "<h1>www.pracuj.pl</h1><h2>Sprawdzanie, czy jesteś człowiekiem. Może to potrwać kilka sekund.</h2><p>Ta witryna jest chroniona przed złośliwymi botami.</p><input type=hidden name=cf-turnstile-response><div>Ray ID: 0123456789abcdef</div><div>Wydajność i bezpieczeństwo dzięki Cloudflare</div>"


def test_strona_sprawdzajaca_konczy_prace_okna(wyslij, monkeypatch):
    """Gdy portal sprawdza, czy odwiedza go człowiek, program zamyka okno i oddaje formularz człowiekowi, bez ponawiania."""
    monkeypatch.setattr(formularz, "_czekaj_na_zamkniecie", lambda ctx: pytest.fail("okno miało się zamknąć"))
    start = time.monotonic()
    w, odebrane = wyslij(przed=CLOUDFLARE + "<!--", dodatek="", opoznienie=10**9)
    assert w.stan == "przegladarka" and "człowiekiem" in w.opis and odebrane == [] and time.monotonic() - start < 25


def test_sprawdzanie_po_wyslaniu_to_wynik_niepewny(wyslij, monkeypatch):
    """Formularz poszedł, ale zamiast podziękowania pokazała się strona sprawdzająca."""
    monkeypatch.setattr(formularz, "_czekaj_na_zamkniecie", lambda ctx: pytest.fail("okno miało się zamknąć"))
    podmiana = "<script>{ const wyslij = fetch; window.fetch = (...a) => wyslij(...a).then(() => { document.body.innerHTML = `" + CLOUDFLARE + "`; return new Promise(() => {}); }); }</script>"
    w, odebrane = wyslij(dodatek=podmiana)
    assert w.stan == "niepewna" and "poczcie" in w.opis and len(odebrane) == 1
