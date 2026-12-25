"""Wypełnianie formularzy rekrutacyjnych w widocznym oknie Chrome.

Ostatni przycisk klika tylko w obsługiwanych, prostych formularzach i tylko gdy: Twój plik CV jest dołączony,
wszystkie pola mają odpowiedź i nie ma CAPTCHA ani logowania. W każdym innym przypadku zostawia otwarte okno Tobie.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .. import okna_windows
from ..config import KATALOG, Config
from ..pobieranie import BLOKADA_PROFILU, BladPobierania, ProfilZajety, czysta_strona, otworz_kontekst, profil_zajety, program_przegladarki, wez_profil, zamknij_kontekst
from ..text import czysc, norm
from .pola import Kontekst, Pole, decyduj, jako_pytanie

log = logging.getLogger("aplikator.formularz")

WYSLIJ = re.compile(r"^(aplikuj( teraz)?|zaaplikuj|wyslij( aplikacje| zgloszenie| cv| formularz)?|potwierdz i wyslij|submit( application| my application)?|send( application)?|apply( now)?)$")
DALEJ = re.compile(r"^(dalej|nastepn\w+( krok)?|kontynuuj|przejdz dalej|next( step)?|continue( to next step)?|review( your application)?|sprawdz( swoja aplikacje)?|podsumowanie)$")
ODRZUC_CIASTKA = re.compile(r"^(odrzuc( wszystkie)?|tylko niezbedne|niezbedne|nie zgadzam sie|kontynuuj bez akceptacji|reject( all)?|decline( all)?|only necessary|necessary only|use necessary cookies only)$")
# Te dwa liczą się tylko wewnątrz banera cookies
DOSTOSUJ_CIASTKA = re.compile(r"^(dostosuj|ustawienia|zarzadzaj|customi[sz]e|manage|cookie settings|settings|preferences)( .{0,30})?$")
ZAPISZ_CIASTKA = re.compile(r"^(zapisz|potwierdz|zatwierdz|save|confirm)( .{0,30})?$|^(akceptuj|zezwol na|accept|allow) (wybrane|zaznaczone|wybor|selected|selection)$")
ADRES_LOGOWANIA = re.compile(r"^(login|logowanie|signin|sso|auth|accounts)\.", re.I)
POTWIERDZENIE = re.compile(r"dziekujemy za (zlozenie|przeslanie|wyslanie|twoja|aplikac|zgloszeni)|aplikacja (zostala |wlasnie )?(wyslana|przeslana|przyjeta)|zgloszenie (zostalo )?(wyslane|przyjete|zapisane)|"
                           r"twoja aplikacja jest juz u pracodawcy|wyslalismy (twoja|twoje)|thank you for (applying|your application|submitting)|application (has been |was )?(successfully )?(sent|submitted|received)|your application was sent")
ADRES_POTWIERDZENIA = re.compile(r"podziekowani|dziekujemy|thank-?you|potwierdzenie|aplikacja-wyslana|application-(sent|submitted)|/sukces|/success", re.I)
BLEDY = re.compile(r"pole (jest )?wymagane|to pole jest obowiazkowe|uzupelnij|nieprawidlow|required field|is required|please (enter|select|complete)|this field")

_WSPOLNE = (KATALOG / "pomocnik" / "strona.js").read_text(encoding="utf-8")
_ZBIERZ = "() => { " + _WSPOLNE + "\n return apl.zbierz(); }"

_BANER = r"""() => {
  const widoczny = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const tekst = e => (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
  const klik = k => [...k.querySelectorAll('button, [role=button], input[type=button], a')].filter(e => widoczny(e) && tekst(e) && tekst(e).length < 60);
  for (const z of klik(document).filter(e => /^(akceptuj|zaakceptuj|zgadzam|zezw|przyjmij|accept|allow|agree|i agree|i accept)/i.test(tekst(e)))) {
    let b = z.parentElement;
    while (b && b !== document.body && !/cookie|ciastecz|prywatno|privacy/i.test(b.innerText || '')) b = b.parentElement;
    if (!b || b === document.body || b.querySelector('input[type=file], input[type=email], textarea')) continue;      // to formularz, a nie baner
    const wlaczone = [...b.querySelectorAll('input[type=checkbox], [role=switch], [role=checkbox]')].filter(e => !e.disabled && e.getAttribute('aria-disabled') !== 'true' && (e.checked === true || e.getAttribute('aria-checked') === 'true'));
    wlaczone.forEach((e, i) => e.setAttribute('data-aplz', String(i)));
    return {wlaczone: wlaczone.length, przyciski: klik(b).map((e, i) => { e.setAttribute('data-aplc', String(i)); return {nr: i, tekst: tekst(e)}; })};
  }
  return null;
}"""

_STRONA = r"""() => {
  const widoczny = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const pola = [...document.querySelectorAll('input, select, textarea')].filter(e => !['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(e.type) && (e.type === 'file' || widoczny(e)));
  const napisy = [...document.querySelectorAll('button, a, [role=button]')].filter(widoczny).map(e => (e.innerText || '').replace(/\s+/g, ' ').trim());
  return {pola: pola.length, plik: pola.some(e => e.type === 'file'), haslo: pola.some(e => e.type === 'password'),
          firma: napisy.some(x => /^kontynuuj aplikowanie$/i.test(x)),
          konta: napisy.some(x => /^(kontynuuj|zaloguj|continue|sign in|log in).{0,14}(google|facebook|apple|linkedin)/i.test(x))};
}"""

# Czy kliknięcie w środek przycisku trafi w przycisk, a nie w coś, co go zasłania
_ODSLONIETY = r"""e => {
  for (const blok of ['center', 'end', 'start']) {
    e.scrollIntoView({block: blok, behavior: 'instant'});
    const r = e.getBoundingClientRect(), x = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (x && (x === e || e.contains(x))) return true;
  }
  return false;
}"""

# Inne dokumenty widoczne na stronie, np. stare CV zapisane w profilu na portalu
_INNE_PLIKI = r"""nazwa => [...new Set((document.body.innerText.match(/[\p{L}\d_][\p{L}\d_ .()+-]{0,90}\.(?:pdf|docx?|odt|rtf)(?![\p{L}\d])/giu) || []).map(x => x.trim()))].filter(x => !x.includes(nazwa))"""

_SZKIELET = r"""() => {
  const k = document.body.cloneNode(true);
  k.querySelectorAll('script, style, svg, img, iframe, noscript, link').forEach(e => e.remove());
  k.querySelectorAll('*').forEach(e => [...e.attributes].forEach(a => { if (['value', 'href', 'src', 'style'].includes(a.name) || a.name.startsWith('data-apl')) e.removeAttribute(a.name); }));
  return k.innerHTML.replace(/\s+/g, ' ').slice(0, 300000);
}"""

_PRZYCISKI = "() => { " + _WSPOLNE + "\n return apl.przyciski(); }"
_SPRAWDZANIE = "() => { " + _WSPOLNE + "\n return apl.sprawdzanie(); }"

_PRZESZKODY = r"""() => ({
  haslo: [...document.querySelectorAll('input[type=password]')].some(e => e.getBoundingClientRect().height > 0),
  captcha: [...document.querySelectorAll('iframe[src*="recaptcha/api2/anchor"], iframe[src*="recaptcha/enterprise/anchor"], iframe[src*="hcaptcha.com"], iframe[src*="challenges.cloudflare.com"], .g-recaptcha:not([data-size=invisible]), .h-captcha')]
      .some(e => { const r = e.getBoundingClientRect(); return r.width > 60 && r.height > 30 && getComputedStyle(e).visibility !== 'hidden'; })
})"""


@dataclass
class WynikWysylki:
    stan: str                          # wyslana | pytania | przegladarka | przerwane | reczne | niepewna | blad
    opis: str = ""
    pytania: list[dict[str, Any]] = field(default_factory=list)


CZLOWIEK = "Strona sprawdza, czy jesteś człowiekiem, i nie wpuszcza okna sterowanego przez aplikację. Dokończ formularz w swojej przeglądarce"


def wypelnij_strone(strona: Any, k: Kontekst, pdf: Path, *, auto: bool, przed_wyslaniem: Callable[[], None], czekaj: int = 25, opisz: Callable[..., None] = lambda *a: None) -> WynikWysylki:
    """Przechodzi przez formularz na otwartej stronie. Z auto=False nigdy nie klika przycisku wysyłającego."""
    cv_dolaczone = False
    wpisane = zaslonieto = 0
    puste: list[str] = []

    def baner_w_trakcie() -> bool:
        """Baner cookies wszedł po wypełnieniu, a zapisanie zgód mogło przeładować stronę: trzeba ją wypełnić od nowa."""
        nonlocal zaslonieto, cv_dolaczone
        if zaslonieto >= 3 or not _ciastka(strona):
            return False
        zaslonieto += 1
        cv_dolaczone = False
        _gotowa(strona)
        return True

    for _ in range(12):
        if strona.evaluate(_SPRAWDZANIE):
            return WynikWysylki("przegladarka", CZLOWIEK)
        _ciastka(strona)
        if strona.evaluate(_PRZESZKODY)["captcha"]:
            return WynikWysylki("przegladarka", "Formularz ma CAPTCHA, więc dokończ go w swojej przeglądarce")
        if wymaga_logowania(strona):
            return WynikWysylki("przegladarka", "Strona wymaga zalogowania, więc dokończ formularz w swojej przeglądarce")
        if auto and (inne_konto := _inne_konto(strona, k)):
            return WynikWysylki("pytania", "Na Pracuj.pl zalogowane jest inne konto", [inne_konto])
        if auto and not cv_dolaczone:
            podmienione = _ustaw_cv(strona, pdf)
            if podmienione is False:
                return WynikWysylki("reczne", f"Nie udało się zamienić CV z konta na to z podglądu, więc nic nie wysłałem. Zrób to w otwartym oknie, plik: {pdf}")
            cv_dolaczone = bool(podmienione)
        pola = [Pole(**p) for p in strona.evaluate(_ZBIERZ)]
        for p in pola:
            p.opis = czysc(p.opis)
        decyzje = [(p, decyduj(p, k)) for p in pola]
        przyciski = strona.evaluate(_PRZYCISKI)
        opisz(strona, decyzje, przyciski)
        pytania = [p for p, d in decyzje if d.rodzaj == "pytanie"]
        if pytania and auto:
            return WynikWysylki("pytania", "Formularz pyta o rzeczy, których nie było w podglądzie", [jako_pytanie(p) for p in pytania])
        puste += [p.opis for p in pytania]
        nieudane = ""
        for p, d in decyzje:
            if d.rodzaj == "plik" and cv_dolaczone:
                continue                # CV już jest, drugie pole to dodatkowe załączniki
            if p.maks and len(d.wartosc) > p.maks:
                return WynikWysylki("przerwane", f"Nic nie zostało wysłane: tekst w polu „{p.opis}” ma {len(d.wartosc)} znaków, a formularz przyjmuje {p.maks}. Skróć go w podglądzie i kliknij „Wyślij” jeszcze raz")
            try:
                cv_dolaczone |= _wpisz(strona, p, d.rodzaj, d.wartosc, pdf)
                wpisane += d.rodzaj not in ("pomin", "pytanie")
            except Exception as e:
                if strona.is_closed():
                    raise
                log.info("Pole „%s”: %s", p.opis, e)
                if p.wymagane and auto:
                    nieudane = p.opis
                    break
        if baner_w_trakcie():
            continue
        if strona.evaluate(_BANER):
            return WynikWysylki("reczne", "Pytanie o cookies zasłania formularz i nie da się w nim odmówić. Zdecyduj w otwartym oknie i dokończ formularz")
        if nieudane:
            return WynikWysylki("reczne", f"Nie udało się wypełnić pola „{nieudane}”. Dokończ w otwartym oknie")
        przyciski = strona.evaluate(_PRZYCISKI)
        dalej = next((b for b in przyciski if DALEJ.match(norm(b["tekst"]))), None)
        wyslij = next((b for b in reversed(przyciski) if WYSLIJ.match(norm(b["tekst"]))), None)
        if not auto and not wpisane:
            return WynikWysylki("reczne", "Otworzyłem stronę oferty w osobnym oknie. Kliknij na niej „Aplikuj”, dołącz CV z podglądu i wyślij formularz")
        if not auto:
            co = f" Do uzupełnienia: {', '.join(dict.fromkeys(x for x in puste if x))[:300]}." if puste else ""
            return WynikWysylki("reczne", f"Wypełniłem w otwartym oknie pola, które znam.{co} Sprawdź całość i wyślij formularz samodzielnie")
        if not (wyslij or dalej):
            return WynikWysylki("reczne", "Nie rozpoznałem przycisku wysyłającego. Dokończ w otwartym oknie")
        cel = dalej or wyslij
        if not dalej:
            if not cv_dolaczone:
                return WynikWysylki("reczne", f"Nie znalazłem pola na plik CV, więc nic nie wysłałem. Dokończ w otwartym oknie i dołącz plik {pdf}")
            if inne := strona.evaluate(_INNE_PLIKI, pdf.name):
                return WynikWysylki("reczne", f"Na stronie widać też inny plik: {inne[0][:80]}. Sprawdź w otwartym oknie, czy wybrane jest {pdf.name}, i wyślij formularz")
            if strona.evaluate("() => [...document.querySelectorAll('form')].some(f => f.querySelector('[data-apl]') && !f.checkValidity())"):
                return WynikWysylki("reczne", "Formularz ma nieuzupełnione pola. Dokończ w otwartym oknie")
        przycisk = strona.locator(f'[data-aplb="{cel["nr"]}"]').first
        if not przycisk.evaluate(_ODSLONIETY):
            if baner_w_trakcie():
                continue
            return WynikWysylki("reczne", f"Coś zasłania przycisk „{cel['tekst']}”. Dokończ w otwartym oknie")
        if not dalej:
            bylo = {x.group(0) for x in POTWIERDZENIE.finditer(norm(strona.evaluate("() => document.body.innerText")))}
            przed_wyslaniem()
            przycisk.click(timeout=8000)
            return _potwierdzenie(strona, czekaj, bylo)
        przed = strona.evaluate("() => document.body.innerText.slice(0, 4000)")
        przycisk.click(timeout=8000)
        if not _zmienila_sie(strona, przed):
            return WynikWysylki("reczne", "Formularz nie przechodzi do następnego kroku. Dokończ w otwartym oknie")
    return WynikWysylki("reczne", "Formularz ma więcej kroków niż zwykle. Dokończ w otwartym oknie")


def _czekaj_az(strona: Any, warunek: Callable[[], bool], sekundy: float = 30) -> bool:
    """Czeka na zmianę na stronie, także przez jej przeładowanie."""
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        try:
            if warunek():
                return True
        except Exception:
            if strona.is_closed():
                raise
        strona.wait_for_timeout(300)
    return False


def _ustaw_cv(strona: Any, pdf: Path) -> bool | None:
    """Pracuj.pl i eRecruiter same dołączają CV zapisane na koncie. Zdejmuje je z tego formularza i dodaje plik z podglądu.
    None: to inny formularz, zwykłe pole na plik wypełni reszta programu. Na koncie nic się nie zmienia."""
    nazwa, poczatek = pdf.name, pdf.name[:14]             # portal może skracać długie nazwy na ekranie
    jest = lambda: strona.get_by_text(re.compile("^" + re.escape(poczatek))).first.is_visible()
    if strona.locator('[data-test="input-firstName"]').count():             # formularz Pracuj.pl
        z_cv = strona.locator('[data-test="radio-withCV"]')
        if z_cv.count() and not z_cv.first.is_checked():
            z_cv.first.check(force=True)
            strona.wait_for_timeout(500)
        pole, karta = strona.locator('input[type=file][name^="cvFiles"]'), strona.locator('[data-test="button-selectedCvPrimaryAction"]')
        _czekaj_az(strona, lambda: pole.count() + karta.count() > 0, 10)      # lista plików z konta wczytuje się po chwili
        for _ in range(4):
            if pole.count() or not karta.count():
                break
            strona.get_by_role("button", name="Więcej", exact=True).first.click(timeout=5000)
            strona.get_by_text("Usuń z formularza", exact=True).first.click(timeout=5000)
            strona.wait_for_timeout(700)
        if not _czekaj_az(strona, lambda: pole.count() > 0, 5):
            return False
        pole.first.set_input_files(str(pdf))
        return _czekaj_az(strona, jest)
    pole = strona.locator('input[type=file][name$="fuCv"]')
    if pole.count():                                                          # formularz eRecruiter
        pliki = strona.locator("table.uploaded-cv-files tr:has(a.btn-delete)")
        obce = lambda: [i for i in range(pliki.count()) if nazwa not in pliki.nth(i).inner_text()]
        for _ in range(6):
            if not (zbedne := obce()):
                break
            ile = pliki.count()
            pliki.nth(zbedne[0]).locator("a.btn-delete").click(timeout=5000)
            if not _czekaj_az(strona, lambda: strona.locator('input[type=file][name$="fuCv"]').count() > 0 and pliki.count() < ile):
                return False
            strona.wait_for_timeout(500)
        if not pliki.count():
            pole.first.set_input_files(str(pdf))
        return _czekaj_az(strona, lambda: pliki.count() == 1 and poczatek in pliki.first.inner_text())
    return None


_KONTO = r"""() => { const e = document.querySelector('[data-test="input-email"], input[name$="tbMail"]'); return e ? e.value.trim() : ''; }"""


def _inne_konto(strona: Any, k: Kontekst) -> dict[str, Any] | None:
    """Pytanie, gdy na Pracuj.pl zalogowane jest inne konto niż to, z którego aplikacja czyta statusy."""
    jest = strona.evaluate(_KONTO) if k.pracuj and k.konto else ""
    if not jest or jest.lower() == k.konto.lower():
        return None
    klucz = norm(f"konto na pracuj.pl {jest}")
    return None if norm(k.odpowiedzi.get(klucz, "")) == "tak" else {
        "klucz": klucz, "typ": "tak_nie", "opcje": ["tak", "nie"], "wymagane": True,
        "tresc": f"Na Pracuj.pl zalogowane jest konto {jest}, a aplikacja czyta pocztę {k.konto}, więc nie zobaczy, co się dzieje z tą aplikacją. Wysłać mimo to? Żeby zmienić konto, użyj „Zmień konto” w „Połączeniach”"}


def _zmienila_sie(strona: Any, przed: str, sekundy: float = 6) -> bool:
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        strona.wait_for_timeout(400)
        try:
            if strona.evaluate("() => document.body.innerText.slice(0, 4000)") != przed:
                strona.wait_for_timeout(600)
                return True
        except Exception:               # strona właśnie się przeładowuje
            if strona.is_closed():
                raise
    return False


def wymaga_logowania(strona: Any) -> bool:
    """Osobny adres logowania, pole hasła albo sam e-mail z przyciskami w rodzaju „Kontynuuj z Google”."""
    if ADRES_LOGOWANIA.match(urlsplit(strona.url).hostname or ""):
        return True
    s = strona.evaluate(_STRONA)
    return s["haslo"] or s["konta"] and not s["plik"] and s["pola"] <= 2


def _gotowa(strona: Any, sekundy: float = 15, baner: float = 0) -> None:
    """Czeka, aż na stronie pojawią się pola albo logowanie, a przy pierwszej wizycie także na baner cookies, który wchodzi z opóźnieniem."""
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        try:
            s = strona.evaluate(_STRONA)
            if s["pola"] or s["konta"] or s["firma"] or strona.evaluate(_SPRAWDZANIE):
                break
        except Exception:               # trwa przekierowanie
            if strona.is_closed():
                raise
        strona.wait_for_timeout(300)
    koniec = time.monotonic() + baner
    while time.monotonic() < koniec:
        if _ciastka(strona):
            return _gotowa(strona, sekundy)
        strona.wait_for_timeout(400)
    strona.wait_for_timeout(300)


def _ciastka(strona: Any) -> bool:
    """Baner cookies: zostają tylko niezbędne, także gdy trzeba przejść przez „Dostosuj” i „Zapisz wybór”.
    Gdy nie da się odmówić, niczego nie klika. Zwraca, czy coś zostało kliknięte."""
    kliknieto = False
    for _ in range(4):
        try:
            baner = strona.evaluate(_BANER)
            przyciski, gdzie = (baner["przyciski"], "data-aplc") if baner else (strona.evaluate(_PRZYCISKI), "data-aplb")
            znajdz = lambda wzor: next((b["nr"] for b in przyciski if wzor.match(norm(b["tekst"]))), None)
            nr = znajdz(ODRZUC_CIASTKA)
            if nr is None and baner and (zapisz := znajdz(ZAPISZ_CIASTKA)) is not None:
                for i in range(baner["wlaczone"]):
                    strona.locator(f'[data-aplz="{i}"]').first.click(timeout=2500, force=True)
                if baner["wlaczone"] and (strona.evaluate(_BANER) or {}).get("wlaczone"):
                    return kliknieto        # dodatkowych zgód nie da się wyłączyć, więc decyzja należy do Ciebie
                nr = zapisz
            if nr is None and baner:
                nr = znajdz(DOSTOSUJ_CIASTKA)
            if nr is None:
                return kliknieto
            strona.locator(f'[{gdzie}="{nr}"]').first.click(timeout=2500)
            kliknieto = True
            strona.wait_for_timeout(700)
        except Exception as e:
            if strona.is_closed():
                raise
            log.debug("Baner cookies: %s", e)
            strona.wait_for_timeout(700)
    return kliknieto


def _wpisz(strona: Any, p: Pole, rodzaj: str, wartosc: str, pdf: Path) -> bool:
    if rodzaj in ("pomin", "pytanie"):
        return False
    pole = strona.locator(f'[data-apl="{p.nr}"]').first
    if rodzaj == "plik":
        pole.set_input_files(str(pdf))
        strona.wait_for_timeout(700)
        return bool(pole.evaluate("(e, n) => (e.files && [...e.files].some(f => f.name === n)) || document.body.innerText.includes(n)", pdf.name))
    if p.typ == "checkbox":
        if not pole.is_checked():
            pole.check(force=True)
    elif p.typ == "radio":
        i = p.opcje.index(wartosc)
        strona.locator(f'[data-apl="{p.nr}-{i}"]').first.check(force=True)
    elif p.typ == "lista":
        i = p.opcje.index(wartosc)
        strona.locator(f'[data-apl="{p.nr}-{i}"]').first.evaluate("e => { if (!e.checked) e.click(); }")
    elif p.typ == "select":
        pole.select_option(label=wartosc)
    elif wartosc:
        pole.fill(wartosc)
    return False


def _potwierdzenie(strona: Any, czekaj: int, bylo: set[str] = frozenset()) -> WynikWysylki:
    """Po kliknięciu czeka na jednoznaczne potwierdzenie. Bez niego wynik jest niepewny, nigdy nie klika drugi raz.
    bylo: zwroty, które były na stronie już przed kliknięciem, więc niczego nie potwierdzają."""
    koniec = time.monotonic() + czekaj
    while time.monotonic() < koniec:
        try:
            t = norm(strona.evaluate("() => document.body.innerText"))
        except Exception:
            t = ""
        m = next((x for x in POTWIERDZENIE.finditer(t) if x.group(0) not in bylo), None)
        if m:
            return WynikWysylki("wyslana", f"Strona potwierdziła przyjęcie: „{m.group(0)}”")
        if ADRES_POTWIERDZENIA.search(urlsplit(strona.url).path):
            return WynikWysylki("wyslana", "Otworzyła się strona z podziękowaniem za aplikację")
        if t and strona.evaluate(_SPRAWDZANIE):
            break
        strona.wait_for_timeout(500)
    try:
        if BLEDY.search(norm(strona.evaluate("() => document.body.innerText"))) and strona.evaluate(_ZBIERZ):
            return WynikWysylki("reczne", "Strona zgłasza błąd w formularzu i nie przyjęła aplikacji. Popraw go w otwartym oknie")
    except Exception:
        pass
    return WynikWysylki("niepewna", "Formularz został wysłany, ale strona nie pokazała potwierdzenia. Szukam go w Twojej poczcie")


def zapisz_budowe(cfg: Config, nazwa: str, kroki: list[dict[str, Any]], adres: str, decyzje: list[Any], przyciski: list[dict[str, Any]]) -> bool:
    """Dopisuje do data/formularze budowę strony formularza (etykiety, typy, przyciski), bez wpisanych danych. Przydaje się, gdy coś pójdzie nie tak."""
    u = urlsplit(adres)
    krok = {"adres": f"{u.scheme}://{u.netloc}{u.path}", "przyciski": [b["tekst"] for b in przyciski],
            "pola": [{"typ": p.typ, "opis": p.opis, "nazwa": p.nazwa, "wymagane": p.wymagane, "opcje": p.opcje, "decyzja": d.rodzaj} for p, d in decyzje]}
    if kroki and kroki[-1] == krok:
        return False
    kroki.append(krok)
    try:
        kat = cfg.dane_dir / "formularze"
        kat.mkdir(parents=True, exist_ok=True)
        (kat / f"{nazwa}.json").write_text(json.dumps(kroki, ensure_ascii=False, indent=1), encoding="utf-8")
        for stary in sorted(kat.iterdir())[:-20]:
            stary.unlink()
    except OSError as e:
        log.info("Opis formularza: %s", e)
    return True


def _opis_formularza(cfg: Config) -> Callable[..., None]:
    kroki: list[dict[str, Any]] = []
    nazwa = f"{datetime.now():%Y%m%d_%H%M%S}"

    def zapisz(strona: Any, decyzje: list[Any], przyciski: list[dict[str, Any]]) -> None:
        try:
            zapisz_budowe(cfg, nazwa, kroki, strona.url, decyzje, przyciski)
            (cfg.dane_dir / "formularze" / f"{nazwa}.html").write_text(strona.evaluate(_SZKIELET), encoding="utf-8")
        except Exception as e:
            log.info("Opis formularza: %s", e)
    return zapisz


def wyslij_formularzem(cfg: Config, adres: str, k: Kontekst, pdf: Path, *, auto: bool, przed_wyslaniem: Callable[[], None],
                       po_wyniku: Callable[[WynikWysylki], None]) -> None:
    """Otwiera okno, wypełnia formularz i oddaje wynik. Gdy zostaje coś dla Ciebie, okno czeka, aż je zamkniesz."""
    from playwright.sync_api import sync_playwright
    if OKNO["otwarte"] and not OKNO["w_tle"]:
        po_wyniku(WynikWysylki("przerwane", OTWARTE_OKNO))
        return
    if not wez_profil():
        po_wyniku(WynikWysylki("przerwane", OTWARTE_OKNO if OKNO["otwarte"] else "Nic nie zostało wysłane, bo otwarte jest jeszcze okno poprzedniego formularza. Dokończ je i zamknij, a potem kliknij „Wyślij” jeszcze raz"))
        return
    oddane = kliknieto = False

    def klikam() -> None:
        nonlocal kliknieto
        przed_wyslaniem()
        kliknieto = True

    try:
        with sync_playwright() as pw:
            ctx = otworz_kontekst(pw, cfg, widoczna=True)
            s = czysta_strona(ctx)
            s.goto(adres, wait_until="domcontentloaded", timeout=60000)
            firma = ""
            try:
                _gotowa(s, baner=5)
                if auto and s.evaluate(_STRONA)["firma"]:
                    s, auto, firma = _do_formularza_firmy(ctx, s), False, "Firma zbiera aplikacje na swojej stronie, a nie na Pracuj.pl. "
                    k.pracuj = False
                w = wypelnij_strone(s, k, pdf, auto=auto, przed_wyslaniem=klikam, czekaj=int(cfg.get("wysylka.czekaj_na_potwierdzenie", 25)), opisz=_opis_formularza(cfg))
            except Exception as e:
                log.warning("Formularz %s: %s", adres, e)
                if kliknieto:
                    w = WynikWysylki("niepewna", "Kliknąłem „Wyślij”, ale okno przestało odpowiadać. Sprawdź na portalu lub w poczcie, czy aplikacja doszła")
                elif s.is_closed():
                    w = WynikWysylki("przerwane", "Okno formularza zostało zamknięte. Nic nie zostało wysłane")
                else:
                    w = WynikWysylki("reczne", f"Nie udało się wypełnić formularza do końca ({type(e).__name__}). Dokończ w otwartym oknie")
            if firma and w.stan == "reczne":
                w.opis = firma + w.opis
            if w.stan in ("niepewna", "wyslana"):
                try:
                    s.screenshot(path=str(pdf.parent / "po_wyslaniu.png"))
                except Exception:
                    pass
            po_wyniku(w)
            oddane = True
            if w.stan == "reczne" or w.stan == "niepewna" and not s.evaluate(_SPRAWDZANIE):
                _czekaj_na_zamkniecie(ctx)
            zamknij_kontekst(ctx)
    except ProfilZajety:
        po_wyniku(WynikWysylki("przerwane", OTWARTE_OKNO))
    except Exception as e:
        log.warning("Formularz %s: %s", adres, e)
        if not oddane:
            powod = str(e) if isinstance(e, BladPobierania) else f"Nie udało się otworzyć strony z formularzem ({type(e).__name__})"
            po_wyniku(WynikWysylki("blad", f"{powod}. Nic nie zostało wysłane, możesz spróbować jeszcze raz"))
    finally:
        BLOKADA_PROFILU.release()


def _do_formularza_firmy(ctx: Any, s: Any) -> Any:
    """Część ofert z Pracuj.pl prowadzi do formularza na stronie firmy. Zwraca kartę, w której się otworzył."""
    bylo = len(ctx.pages)
    s.get_by_text("Kontynuuj aplikowanie", exact=True).first.click(timeout=8000)
    _czekaj_az(s, lambda: len(ctx.pages) > bylo or "pracuj.pl" not in (urlsplit(s.url).hostname or ""), 15)
    nowa = ctx.pages[-1] if len(ctx.pages) > bylo else s
    nowa.wait_for_load_state("domcontentloaded", timeout=30000)
    _gotowa(nowa, baner=3)
    return nowa


def _czekaj_na_zamkniecie(ctx: Any, minuty: int = 30) -> None:
    koniec = time.monotonic() + minuty * 60
    try:
        while time.monotonic() < koniec and ctx.pages:
            ctx.pages[0].wait_for_timeout(1000)
    except Exception:
        pass


# --- Zwykłe okno, w którym portal prosi Cię o potwierdzenie ---
OKNO: dict[str, Any] = {"otwarte": False, "adres": "", "w_tle": False}
CZAS_NA_ZAPIS = 35.0                # Chrome zapisuje sesję na dysk co 30 s, więc wcześniej go nie kończę
OTWARTE_OKNO = ("Nic nie zostało wysłane, bo otwarte jest jeszcze okno Chrome tej aplikacji. Zamknij je całe, ze wszystkimi kartami, i kliknij „Wyślij” jeszcze raz. "
                "Jeśli nie widzisz żadnego okna, naciśnij Ctrl+Shift+Esc i w części „Procesy w tle” zakończ „Google Chrome”")


def stan_okna(cfg: Config) -> str:
    """Dla strony: „otwarte” (okno do zamknięcia), „w_tle” (Chrome bez okna jest właśnie kończony) albo nic."""
    if OKNO["otwarte"]:
        return "w_tle" if OKNO["w_tle"] else "otwarte"
    return "otwarte" if not BLOKADA_PROFILU.locked() and profil_zajety(cfg) else ""


def otworz_okno(cfg: Config, adres: str) -> None:
    """Zwykłe okno Chrome na profilu aplikacji, bez sterowania z programu: do potwierdzeń, które robisz sam. Funkcja kończy się, gdy zamkniesz okno."""
    if not wez_profil():
        raise RuntimeError("Przeglądarka aplikacji jest zajęta")
    try:
        cfg.profil_dir.mkdir(parents=True, exist_ok=True)
        OKNO.update(otwarte=True, adres=adres)
        # Bez dodatków i synchronizacji: dodatek z Twojego konta Google potrafi trzymać Chrome w tle po zamknięciu okna
        _pilnuj_okna(cfg, subprocess.Popen([
            program_przegladarki(), f"--user-data-dir={cfg.profil_dir}", "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
            "--disable-extensions", "--disable-sync", "--disable-search-engine-choice-screen", "--new-window", adres]))
    finally:
        OKNO.update(otwarte=False, adres="", w_tle=False)
        BLOKADA_PROFILU.release()


def dopilnuj_starego_okna(cfg: Config) -> bool:
    """Chrome z profilem aplikacji, który został po jej poprzednim uruchomieniu. Zwraca, czy był i czy już go nie ma."""
    if not profil_zajety(cfg) or not wez_profil():
        return False
    OKNO.update(otwarte=True, adres="")
    try:
        _pilnuj_okna(cfg)
    finally:
        OKNO.update(otwarte=False, adres="", w_tle=False)
        BLOKADA_PROFILU.release()
    return True


def _pilnuj_okna(cfg: Config, p: subprocess.Popen | None = None) -> None:
    """Czeka, aż zamkniesz okno. Chrome, który po tym zostaje w tle bez okna, jest kończony: na ekranie nie ma już czego zamknąć,
    a profil byłby zajęty bez końca. Okna, które widać, aplikacja nigdy nie zamyka."""
    start, bylo_okno, bez_okna_od = time.monotonic(), p is None, None
    while (p is not None and p.poll() is None) or profil_zajety(cfg):
        teraz, pid = time.monotonic(), okna_windows.proces(cfg.profil_dir)
        if pid and okna_windows.ma_okno(pid):
            bylo_okno, bez_okna_od = True, None
        elif pid and (bylo_okno or teraz - start > 90):     # świeżo uruchomiony Chrome pokazuje okno dopiero po chwili
            bez_okna_od = teraz if bez_okna_od is None else bez_okna_od
            if teraz - bez_okna_od >= CZAS_NA_ZAPIS:
                log.info("Chrome bez okna trzyma profil aplikacji, kończę proces %s", pid)
                if not okna_windows.zakoncz(pid):
                    OKNO["w_tle"], bez_okna_od = False, teraz + 60      # w aplikacji zostaje podpowiedź, jak zakończyć go samemu
        else:
            bez_okna_od = None
        OKNO["w_tle"] = bez_okna_od is not None and teraz >= bez_okna_od
        time.sleep(1)
