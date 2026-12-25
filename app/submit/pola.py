"""Decyzje, co wpisać w pole formularza. Nieznane pytania zostawia Tobie."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..mastercv import MasterCV, odpowiedz_o_doswiadczenie, przedzial
from ..text import czysc, norm


@dataclass
class Pole:
    nr: int
    typ: str                 # text, email, tel, textarea, select, radio, lista (rozwijana z kratkami), checkbox, file, date, number, wybor (lista z przycisku)
    opis: str                # etykieta widoczna dla człowieka
    nazwa: str = ""          # atrybuty name/id/autocomplete, pomocniczo
    wymagane: bool = False
    opcje: list[str] = field(default_factory=list)
    wartosc: str = ""
    podpowiedz: str = ""     # placeholder, a przy pliku rodzaje, które przyjmuje pole
    grupa: str = ""          # tekst nad polem na plik albo dłuższy tekst, np. tytuł części formularza
    maks: int = 0            # najwyższa liczba znaków, 0 = bez limitu

    @property
    def klucz(self) -> str:
        return norm(self.opis or self.nazwa).strip(" *:?")[:200]


@dataclass
class Decyzja:
    rodzaj: str              # wartosc, plik, zaznacz, pomin, pytanie
    wartosc: str = ""


@dataclass
class Kontekst:
    dane: dict[str, str]
    wiadomosc: str
    odpowiedzi: dict[str, str]           # klucz pytania -> Twoja odpowiedź
    znane: set[str]                      # klucze pytań, które już widziałeś w aplikacji
    master: MasterCV
    jezyk: str = "pl"
    pracuj: bool = False                 # formularz wypełniony danymi z konta na Pracuj.pl
    zgody: str = "rekrutacyjne"          # rekrutacyjne (także na przyszłe rekrutacje) | wymagane | wszystkie (z marketingowymi)
    konto: str = ""                      # skrzynka, z której aplikacja czyta statusy


_WRAZLIWE = re.compile(r"orzeczeni|niepelnospraw|disab|\bplec\b|gender|ethnic|narodowosc|nationalit|obywatel|citizen|pozwoleni\w* na prac|work permit|visa status|sponsorship|"
                       r"\bpesel\b|data urodz|date of birth|\bwiek\b|\bage\b|stan cywiln|marital|religi|zdrowi|health|karaln|criminal|numer dowodu|passport|paszport")
_PIENIADZE = re.compile(r"wynagrodz|oczekiwani\w* finans|finansow\w* oczekiwan|salary|stawk\w*|pay expectation|compensation|zarobk")
_ZGODA = re.compile(r"zgod|akceptuj|zapozna\w+ sie|przyjmuje do wiadomosci|jestem swiadom|zostal\w+ poinformowan|regulamin|polityk\w* prywatn|klauzul|przetwarzani|consent|\bagree|\baccept|"
                    r"have read|i am aware|privacy|terms|gdpr|rodo|acknowledge")
_ZGODA_DODATKOWA = re.compile(r"przyszl|kolejn\w+ (rekrutac|proces)|future|partner|talent (pool|community)|inn\w+ (rekrutac|proces|podmiot)|other (vacanc|recruit|position)|grup\w+ kapital|udostepni")
_MARKETING = re.compile(r"marketing|newsletter|handlow|reklam|promocyj|job alert|\bupdates\b|informacj\w+ o (nowych|podobnych)|commercial|promotional")
# Kratka, która stwierdza fakt o Tobie, to nie zgoda
_FAKT = re.compile(r"(oswiadczam|potwierdzam|deklaruj\w+|zaswiadczam),? (ze|iz) (posiadam|mam\b|jestem (?!swiadom|poinformowan)|nie (bylem|bylam|jestem|posiadam|mam)|ukonczy)|^(posiadam|mam\b|jestem (?!swiadom|poinformowan)|nie (bylem|jestem|posiadam))|"
                   r"orzeczeni|niepelnospraw|disab|\bi (am (?!aware)|have (a|an|no|never|been)\b|hold\b|possess\b)")


def _wybierz(opcje: list[str], *wzorce: str) -> str:
    for w in wzorce:
        for o in opcje:
            if re.search(w, norm(o)):
                return o
    return ""


def decyduj(p: Pole, k: Kontekst) -> Decyzja:
    """Jedna decyzja dla jednego pola. Kolejność reguł jest ważna."""
    n = p.klucz
    pom = norm(p.nazwa)
    razem = f"{n} {pom}"
    d = k.dane

    # 1. Twoja odpowiedź z aplikacji ma pierwszeństwo
    if n in k.odpowiedzi and k.odpowiedzi[n]:
        w = k.odpowiedzi[n]
        if p.typ == "checkbox":
            return Decyzja("zaznacz") if norm(w) in ("tak", "yes", "true") else Decyzja("pomin")
        if p.opcje:
            traf = next((o for o in p.opcje if norm(o) == norm(w)), "")
            return Decyzja("wartosc", traf) if traf else Decyzja("pytanie")
        return Decyzja("wartosc", w)

    if p.typ == "wybor":
        return Decyzja("pytanie") if p.wymagane and not p.wartosc else Decyzja("pomin")

    # 2. Pliki
    if p.typ == "file":
        if p.grupa and not re.search(r"\bcv\b|zyciorys|resume|curriculum|zdjeci|photo|image|list|letter|portfolio", razem):
            razem = f"{razem} {norm(p.grupa)}"             # „Wybierz plik” nie mówi, co to za pole, a tytuł nad nim tak
            if re.search(r"auto ?(complete|fill)|pre-?fill|automatyczn\w* (uzupeln|wypeln)", razem):
                return Decyzja("pomin")                     # wczytywanie danych z CV: pola są już wypełnione, a CV idzie do właściwej części
        if re.search(r"otherfiles|dodatkow\w* (zalaczn|plik|dokument)", razem):
            return Decyzja("pomin")
        if re.search(r"list motyw|cover letter|motivation", razem) and not re.search(r"\bcv\b|zyciorys|resume", razem):
            return Decyzja("pytanie") if p.wymagane else Decyzja("pomin")
        if re.search(r"zdjeci|fotograf|photo|\b(image|picture|avatar|headshot)\b|portfolio|dyplom|certyfikat|swiadectw|inne dokument|other doc|additional", razem) and not re.search(r"\bcv\b|resume", razem):
            return Decyzja("pytanie") if p.wymagane else Decyzja("pomin")
        if re.fullmatch(r"(\s*(image/[\w.*+-]+|\.(jpe?g|jfif|png|gif|webp|bmp|heic|avif|tiff?|svg))\s*,?)+", p.podpowiedz.lower()):
            return Decyzja("pytanie") if p.wymagane else Decyzja("pomin")        # pole przyjmuje tylko obrazki
        return Decyzja("plik")

    # 3. Zgody. Zaznaczam je wszystkie oprócz marketingowych, chyba że w config.yaml jest inaczej
    if p.typ == "checkbox":
        caly = norm(p.opis)              # klucz jest skrócony, a cel zgody bywa na końcu długiego zdania
        if not caly or _FAKT.search(caly):
            return _nieznane(p, k, zawsze=bool(caly))       # nie wiadomo, na co to zgoda, albo to pytanie o Ciebie
        if _MARKETING.search(caly) and k.zgody != "wszystkie":
            return Decyzja("pytanie") if p.wymagane else Decyzja("pomin")
        dodatkowa = _ZGODA_DODATKOWA.search(caly) or re.search(r"(…|\.\.\.|wiecej|more)$", caly)
        if k.zgody == "wymagane" and (dodatkowa or not re.search(r"rekrutac|recruit|aplikac|application", caly)) and not p.wymagane:
            return Decyzja("pomin")
        return Decyzja("zaznacz") if _ZGODA.search(caly) or dodatkowa else _nieznane(p, k)

    # Pracuj.pl pyta, czy w ogóle dołączyć CV i wiadomość. Są w podglądzie, więc idą
    if p.opcje and (o := _wybierz(p.opcje, r"^dodaje cv$", r"^zalacz wiadomosc$")):
        return Decyzja("wartosc", o)

    # 4. Rzeczy, o których decydujesz tylko Ty
    if _WRAZLIWE.search(n) or _PIENIADZE.search(n):
        return _nieznane(p, k, zawsze=True)

    if not p.opcje:
        # 5. Dane kontaktowe
        if re.search(r"imie i nazwisko|full name|first and last|name and surname|imie nazwisko", razem) or n in ("name", "your name", "twoje imie i nazwisko"):
            return Decyzja("wartosc", f"{d.get('imie', '')} {d.get('nazwisko', '')}".strip())
        if re.search(r"nazwisk|last ?name|surname|family ?name", razem):
            return Decyzja("wartosc", d.get("nazwisko", ""))
        if re.search(r"\bimie\b|\bimiona\b|first ?name|given ?name|^imie", razem):
            return Decyzja("wartosc", d.get("imie", ""))
        if p.typ == "email" or re.search(r"e-?mail", razem):
            if k.pracuj and p.wartosc:
                return Decyzja("pomin")      # zostaje adres konta: po zmianie aplikacja znika z historii i nie przychodzą statusy
            return Decyzja("wartosc", d.get("email", ""))
        if p.typ == "tel" or re.search(r"telefon|phone|mobile|komork|\bnr tel", razem):
            t = d.get("telefon", "")
            osobno = re.search(r"kierunkowy \+\s?(\d+)", p.podpowiedz)              # kierunkowy wybiera się z listy obok pola
            if osobno and not re.sub(r"\D", "", t).startswith(osobno[1]):
                return _nieznane(p, k)
            if k.pracuj or osobno or re.search(r"cyfr|digits|123456789", norm(f"{p.podpowiedz} {p.opis}")):
                t = re.sub(r"\D", "", t)
                t = t[2:] if len(t) == 11 and t.startswith("48") else t
            return Decyzja("wartosc", t)
        if re.search(r"linkedin", razem):
            return Decyzja("wartosc", d.get("linkedin", ""))
        if not p.wymagane and re.search(r"facebook|twitter|instagram|tiktok|youtube|\bxing\b|skype|whats ?app", n):
            return Decyzja("pomin")
        if re.search(r"github|portfolio|repozytor", razem) or re.search(r"^(personal |your |twoja )?(web ?site|web ?page|homepage|strona (www|internetowa))\b", n):
            return Decyzja("wartosc", d.get("github", ""))
        if re.search(r"^(miasto|miejscowosc|city|town|location|lokalizacja|miejsce zamieszkania|current location)", n):
            return Decyzja("wartosc", d.get("miasto", ""))
        if re.search(r"^(kraj|country)", n):
            return Decyzja("wartosc", d.get("kraj", ""))
        # 6. Wiadomość lub list
        if re.search(r"wiadomosc|list motywacyjny|cover letter|message|tresc zgloszenia|notatk\w* dla|informacj\w+ dla (rekrutera|pracodawcy)|dodatkowe informacje", n) and p.typ in ("textarea", "text"):
            return Decyzja("wartosc", k.wiadomosc)
        if p.typ == "textarea" and "?" not in p.opis and not re.search(r"\bwhy\b|dlaczego|opisz|describe", n) and re.search(r"(message|note) (to|for) (the )?(hiring|recruit)|wiadomosc do|cover letter|list motywacyjny", norm(p.grupa)):
            return Decyzja("wartosc", k.wiadomosc)
        if re.search(r"dostepn|od kiedy|kiedy mozesz (zaczac|rozpoczac)|start date|availab|notice period|okres wypowiedzenia", n) and p.typ != "date":
            return Decyzja("wartosc", d.get("dostepnosc", "od zaraz") if k.jezyk == "pl" else "Immediately")
    else:
        if re.search(r"^(kraj|country)", n):
            o = _wybierz(p.opcje, r"^polska$|^poland$")
            return Decyzja("wartosc", o) if o else _nieznane(p, k)
        if re.search(r"wojewodztw|^region\b|voivodeship", n):
            woj = d.get("wojewodztwo") or ("mazowieckie" if norm(d.get("miasto", "")) == "warszawa" else "")
            o = next((x for x in p.opcje if woj and norm(x) == norm(woj)), "")
            return Decyzja("wartosc", o) if o else _nieznane(p, k)
        if re.search(r"wymiar\w* (czasu|etatu|pracy)|working hours|employment type", n) and re.search(r"peln", norm(d.get("wymiar", ""))):
            o = _wybierz(p.opcje, r"^(1 etat|1/1|pelny( etat| wymiar)?|pelen etat|full.?time)( .*)?$")
            return Decyzja("wartosc", o) if o else _nieznane(p, k)
        if re.search(r"dostepn|od kiedy|kiedy mozesz (zaczac|rozpoczac)|start|availab|notice period|okres wypowiedzenia", n):
            o = _wybierz(p.opcje, r"od zaraz|natychmiast|immediate|\bnow\b|^brak$|0 dni")
            return Decyzja("wartosc", o) if o else _nieznane(p, k)

    # 7. Języki z Master CV
    j = re.search(r"angielsk|english", n), re.search(r"niemieck|german", n), re.search(r"polsk|polish", n)
    if any(j) and re.search(r"poziom|znajomosc|level|jak dobrze|proficien|stopien|jezyk", n):
        poziom = "C2" if j[0] else "B1" if j[1] else "ojczysty"
        if not p.opcje:
            return Decyzja("wartosc", {"C2": "C2", "B1": "B1", "ojczysty": "ojczysty" if k.jezyk == "pl" else "native"}[poziom])
        o = {"C2": _wybierz(p.opcje, r"\bc2\b", r"biegl|fluent|proficien|plynn", r"\bc1\b", r"zaawansowan|advanced"),
             "B1": _wybierz(p.opcje, r"\bb1\b", r"srednio|intermediate"),
             "ojczysty": _wybierz(p.opcje, r"ojczyst|native", r"\bc2\b", r"biegl|fluent")}[poziom]
        return Decyzja("wartosc", o) if o else _nieznane(p, k)

    # 8. Doświadczenie według dziedzin. „Brak doświadczenia” nigdy nie jest zaznaczane samo.
    if re.search(r"doswiadczen|experience|ile lat|how many years|staz pracy", n) or (p.opcje and any((przedzial(o) or (0, 0))[1] for o in p.opcje) and re.search(r"\blat|year|rok", norm(" ".join(p.opcje)))):
        o = odpowiedz_o_doswiadczenie(k.master, p.opis, p.opcje, k.jezyk)
        if o and p.typ == "number":
            o = "1" if k.master.dziedzina(p.opis)["poziom"] == "rok" else ""      # type: ignore[index]
        return Decyzja("wartosc", o) if o else _nieznane(p, k, zawsze=True)

    return _nieznane(p, k)


def _nieznane(p: Pole, k: Kontekst, zawsze: bool = False) -> Decyzja:
    """Pytanie, którego nie było w podglądzie. Nieobowiązkowe, które już widziałeś i zostawiłeś puste, pomija."""
    if not p.wymagane and p.klucz in k.znane:
        return Decyzja("pomin")
    if not p.wymagane and not p.opis and not zawsze:
        return Decyzja("pomin")      # ukryte pola techniczne bez etykiety
    return Decyzja("pytanie")


def jako_pytanie(p: Pole) -> dict[str, Any]:
    typ = "wybor" if p.opcje else "tak_nie" if p.typ == "checkbox" else "dlugi" if p.typ == "textarea" else "data" if p.typ == "date" else "tekst"
    return {"klucz": p.klucz, "tresc": czysc(p.opis or p.nazwa).rstrip(" *"), "typ": typ, "opcje": p.opcje or (["tak", "nie"] if typ == "tak_nie" else []), "wymagane": p.wymagane}
