"""Układa treść ogłoszenia w trzy części: czego wymaga, czego oczekuje, co oferuje.

Działa na nagłówkach ogłoszenia. Niczego nie dopisuje: każdy punkt pochodzi wprost z treści.
"""
from __future__ import annotations

import re

from .text import czysc, norm

_WZORCE: list[tuple[str, str]] = [
    # kolejność ma znaczenie: najpierw rzeczy do pominięcia i "mile widziane"
    ("pomin", r"^(o nas|o firmie|o zespole|kim jestesmy|about (us|the company|the team|asana|visa)|who we are|company description|opis firmy|"
              r"etapy rekrutacji|proces rekrutacji|jak (wyglada|aplikowac)|recruitment process|klauzula|informacja o przetwarzaniu|"
              r"kto jest administratorem|rodo|privacy|equal opportunit|eeo|visa is an eeo|additional information about|benefits map|"
              r"zostan z nami|nasza misja|videos|podobne oferty|dane firmy|znajdz swoje miejsce|jestesmy dumni|location|job id|date posted|"
              r"company name|profession|work arrangement|pay transparency|informacja o przetwarz|poznaj nas|get to know us|what we believe|"
              r"equal employment|additional information$|apply now|rekrutacja$|dodatkowe informacje$|dokumenty nalezy|for more information|"
              r"internship program$|about \\w+$|o (capgemini|accenture|bosch|ing)\\b)"),
    ("mile_widziane", r"(mile widzian|dodatkowy(m)? (plus|atut)|nice to have|would be (a plus|an asset|nice)|preferred qualif|"
                      r"welcome skills|optional|plusem bedzie|atutem bedzie|additional assets|bonus points|have an advantage)"),
    ("oferuje", r"(oferujemy|oferta firmy|co zyskasz|zyskujesz|benefit|what we offer|we offer|we.?ll offer|what you.?ll get|"
                r"what('s| is) in it|w zamian|what you will (learn|gain)|what you.?ll (learn|gain|enjoy)|co na ciebie czeka|co cie czeka|"
                r"czego sie (u nas )?nauczysz|specjalnie dla ciebie|dlaczego warto|why join|our offer|perks|nasza oferta|zapewniamy|"
                r"mozesz liczyc|gwarantujemy|co dajemy|warunki (pracy|zatrudnienia)|co pokochasz|you.?ll love|why choose|you will gain)"),
    ("wymaga", r"(wymagania|wymagamy|oczekujemy|oczekiwani|kogo szukamy|kogo poszukujemy|szukamy osob|idealny kandydat|kwalifikacje|"
               r"requirements|qualifications|what we expect|we expect|about you|your profile|who you are|what you.?ll (need|bring)|what you bring|"
               r"must have|we.?re looking for|we are looking for|dolacz do nas,? jesli|aplikuj,? jesli|ta oferta jest dla ciebie|"
               r"jestes (idealn|osoba)|^profil|doswiadczenie i umiejetnosci|umiejetnosci|to be (successful|considered)|to be:?$|skills|"
               r"nasze oczekiwania|od ciebie|co powinienes|minimum|jesli:?$|ideal candidate|candidate profile|twoj profil|^qualification$|"
               r"who can apply|expected competenc|welcome applications)"),
    ("oczekuje", r"(zakres obowiazkow|obowiazki|twoje( codzienne)? zadania|zadania|czym bedziesz|co bedziesz robi|w ramach stazu|"
                 r"twoja rola|responsibilit|what you.?ll do|what you will do|what will you do|your (role|tasks|mission|day)|the role|"
                 r"about the (role|job|position)|daily|duties|main tasks|opis stanowiska|na czym polega|co cie u nas|job description|"
                 r"what you.?ll achieve|glowny zakres|opis oferty|twoj wplyw|key tasks|in this role|^the work$|^o roli$|^project$)"),
]
_SKOMP = [(k, re.compile(w)) for k, w in _WZORCE]


def rodzaj_naglowka(naglowek: str) -> str | None:
    n = norm(naglowek).strip(" :?!.")
    if not n or len(n) > 110:
        return None
    for klucz, wz in _SKOMP:
        if wz.search(n):
            return klucz
    return None


def z_blokow(bloki: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Dzieli bloki (rodzaj, tekst) na sekcje według nagłówków."""
    wynik: dict[str, list[str]] = {"wymaga": [], "mile_widziane": [], "oczekuje": [], "oferuje": []}
    biezaca: str | None = None
    for i, (rodzaj, t) in enumerate(bloki):
        if rodzaj != "punkt" and len(t) <= 110:
            k = rodzaj_naglowka(t)
            nastepny = bloki[i + 1][0] if i + 1 < len(bloki) else ""
            if k and (rodzaj == "naglowek" or t.rstrip().endswith((":", "?")) or nastepny == "punkt"):
                biezaca = None if k == "pomin" else k
                continue
            if rodzaj == "naglowek":
                # podtytuł wewnątrz oferty i wymagań zostawiamy, nieznany nagłówek poza nimi zamyka sekcję
                if biezaca not in ("oferuje", "wymaga", "oczekuje") or nastepny == "naglowek":
                    biezaca = None if nastepny != "punkt" else biezaca
                continue
        # "Wymagania: Python, SQL" w jednym wierszu
        m = re.match(r"^([^:]{3,45}):\s+(\S.*)$", t)
        if m and rodzaj == "akapit":
            k = rodzaj_naglowka(m.group(1))
            if k and k != "pomin":
                biezaca = k
                _dodaj(wynik[k], m.group(2))
                continue
        if biezaca:
            _dodaj(wynik[biezaca], t)
    return wynik


def _dodaj(lista: list[str], t: str) -> None:
    t = czysc(t).strip(" ;,")
    if t and t not in lista and len(lista) < 25:
        lista.append(t)


# --- Fakty rozsiane po treści ---
_FAKTY: dict[str, str] = {
    "godziny": r"\b\d{1,3}\s*(?:-|–|do|to|\+)?\s*\d{0,3}\s*\+?\s*(?:h|godz\w*|hours?)\.?\s*(?:/|w |na |per |a |tyg\w*|weekly)|\b(?:pełn\w+ etat\w*|pełn\w+ wymiar\w*|"
               r"część etatu|niepełn\w+ etat\w*|\d/\d etatu|full[- ]time (?:intern|basis|role|\()|part[- ]time)|\d\s*(?:-|–)?\s*\d?\s*dni w tygodniu|\d+\+? days (?:a|per) week",
    "dyspozycyjnosc": r"\bdyspozycyjn\w+|\bdostępn(?:y|a|ość|ości|y/-?a|y_a|a/dostępny)\b[^.\n]{0,60}(?:godz|tyg|dni|etat|pracy|od |min)|\bavailab(?:le|ility)\b[^.\n]{0,40}(?:work|week|hours|full|start|\d)",
    "start": r"\b(?:od zaraz|start(?:ujemy)?\s?(?:date|stażu|programu)?:|rozpoczęci\w+ (?:stażu|praktyk|pracy|współpracy)|starting (?:in|from|date)|początek stażu|termin rozpoczęcia)",
    "okres": r"\b(?:\d{1,2}|trzy|sześć|three|six|twelve)[- ]?(?:-|–)?\d{0,2}[- ]?(?:miesi\w+|months?|weeks?|tygodni\w*)\b(?!\s*(?:temu|ago))",
    "po_stazu": r"możliwość\w* (?:stałego )?(?:zatrudnienia|pozostania|przedłużenia|dalszej|kontynuacji)|zostaje z nami|perspektyw\w+ (?:\w+ )?(?:zatrudnienia|współpracy|stałej)|"
                r"post-internship|full-time (?:role|offer|employment) after|graduate role|possibility of (?:further|permanent|extending)|considered for the full-time|zatrudnieni\w+ po (?:stażu|zakończeniu)",
    "praktyki_studenckie": r"zaliczeni\w+ (?:obowiązkowych )?praktyk|praktyk\w* (?:studenck|obowiązkow)\w+|zaświadczeni\w+ (?:o odbyciu|dla uczelni)",
    "stawka": r"\b\d[\d\s.,]*(?:\s?(?:-|–|do|to)\s?\d[\d\s.,]*)?\s*(?:zł|PLN)\b",
}
_FAKTY_SK = {k: re.compile(w, re.I) for k, w in _FAKTY.items()}


def _zdania(tresc: str) -> list[str]:
    out = []
    for linia in (tresc or "").split("\n"):
        linia = re.sub(r"\b(min|max|tyg|godz|np|ok|ul|m\.in|tzw|itp|ds|al|nr|mies)\.\s", "\\1.\u2063", linia.lstrip("• ").strip())
        out += [z.replace("\u2063", " ").strip() for z in re.split(r"(?<=[.!?;])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ0-9])", linia) if z.strip()]
    return out


def fakty(tresc: str) -> dict[str, str]:
    """Godziny, start, okres itp. jako dosłowne zdania z ogłoszenia (najwyżej przycięte z „…”)."""
    zdania = _zdania(tresc)
    wynik: dict[str, str] = {}
    for klucz, wz in _FAKTY_SK.items():
        for z in zdania:
            m = wz.search(z)
            if not m or (klucz == "stawka" and re.search(r"mln|mld|milion|miliard|karta|voucher|bon\b|kapita", z, re.I)):
                continue
            if len(z) > 170:
                od = max(0, m.start() - 70)
                do = min(len(z), m.end() + 70)
                od = z.rfind(" ", 0, od) + 1 if od else 0
                kon = z.find(" ", do)
                do = kon if kon != -1 else len(z)
                z = ("…" if od else "") + z[od:do].strip() + ("…" if do < len(z) else "")
            wynik[klucz] = czysc(z).strip(" ;,")
            break
    return wynik


_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def adres_do_aplikacji(tresc: str) -> str:
    """E-mail, na który ogłoszenie każe wysłać CV. Pusty, jeśli kontekst na to nie wskazuje."""
    for m in _MAIL.finditer(tresc or ""):
        okolica = norm(tresc[max(0, m.start() - 160): m.end() + 60])
        if re.search(r"\b(rodo|iod|dpo|privacy|danych osobowych|data protection|inspektor)\b", okolica) or \
                re.match(r"(iod|dpo|rodo|privacy|gdpr|noreply|no-reply)", m.group(0).lower()):
            continue
        if re.search(r"\b(cv|aplikacj|zgloszeni|aplikuj|wysl|przesl|przeslij|resume|apply|send|rekrutacj|recruit)", okolica):
            return m.group(0).strip(".")
    return ""
