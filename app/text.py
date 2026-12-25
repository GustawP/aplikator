"""Narzędzia tekstowe: normalizacja, rozpoznawanie języka, dzielenie HTML na bloki."""
from __future__ import annotations

import html as _html
import re
import unicodedata
from functools import lru_cache

from bs4 import BeautifulSoup, NavigableString, Tag

_ZAMIANA = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "–": "-", "—": "-", "’": "'", "\u200b": "", "\xa0": " "})


@lru_cache(maxsize=20000)
def norm(s: str) -> str:
    """Małe litery, bez polskich znaków, pojedyncze spacje."""
    s = (s or "").translate(_ZAMIANA)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def czysc(s: str | None) -> str:
    """Porządkuje białe znaki i encje HTML, zachowuje polskie litery."""
    s = _html.unescape(s or "").replace("\u200b", "").replace("\xa0", " ").replace("\u2028", " ")
    return re.sub(r"\s+", " ", s).strip()


def slowa(s: str) -> list[str]:
    """Słowa z zachowaniem nazw technologii typu c#, c++, .net, pl/sql."""
    return re.findall(r"\.?[a-z0-9]+(?:[+#]+|(?:[./_-][a-z0-9]+)*)", norm(s))


def ten_sam_rdzen(a: str, b: str) -> bool:
    """Czy dwa słowa to odmiany tego samego wyrazu (przybliżenie po wspólnym początku)."""
    if a == b:
        return True
    if len(a) < 4 or len(b) < 4 or re.search(r"[0-9+#./]", a + b):
        return False
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= 4 and n >= 0.6 * max(len(a), len(b))


_PL = set("i w z na do sie jest oraz lub dla nie to za od po przy jako przez ktory nasz twoj twoje praca pracy umowa mile widziane zespole".split())
_EN = set("and the of to in for with you your we our is are on as a an will be work team experience skills".split())
_INNE = {
    "de": set("und der die das wir mit fur dich deine sie zu auf bei ein eine".split()),
    "fr": set("et le la les des vous nous pour avec dans votre une est sur".split()),
    "uk": set(),
}


def jezyk(tekst: str) -> str:
    """Zwraca 'pl', 'en' albo kod innego języka. Puste teksty traktuje jak polskie."""
    if not tekst or not tekst.strip():
        return "pl"
    cyrylica = len(re.findall(r"[\u0400-\u04ff]", tekst))
    if cyrylica > 0.3 * max(1, len(re.findall(r"\w", tekst))):
        return "uk"
    w = re.findall(r"[a-z]+", norm(tekst))
    if not w:
        return "pl"
    wynik = {
        "pl": sum(x in _PL for x in w) + 2 * len(re.findall(r"[ąćęłńśźż]", tekst.lower())) / 4,
        "en": sum(x in _EN for x in w),
        "de": sum(x in _INNE["de"] for x in w),
        "fr": sum(x in _INNE["fr"] for x in w),
    }
    naj = max(wynik, key=wynik.get)
    return naj if wynik[naj] > 0 else "pl"


BLOKOWE = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "td", "table",
           "section", "article", "header", "footer", "dt", "dd", "dl", "hr", "main", "aside", "nav", "form"}


def bloki(kod_html: str) -> list[tuple[str, str]]:
    """Zamienia HTML na listę (rodzaj, tekst), gdzie rodzaj to 'naglowek', 'punkt' albo 'akapit'."""
    soup = BeautifulSoup(kod_html or "", "lxml")
    for t in soup(["script", "style", "noscript", "svg", "template", "iframe"]):
        t.decompose()
    linie: list[dict] = [{"rodzaj": "akapit", "czesci": [], "grube": 0, "razem": 0}]

    def nowa(rodzaj: str = "akapit") -> None:
        if linie[-1]["czesci"]:
            linie.append({"rodzaj": rodzaj, "czesci": [], "grube": 0, "razem": 0})
        else:
            linie[-1]["rodzaj"] = rodzaj

    def idz(w, gruby: bool, w_li: bool) -> None:
        for d in getattr(w, "children", []):
            if isinstance(d, NavigableString):
                if type(d) is not NavigableString:
                    continue
                t = str(d)
                if not t.strip():
                    if linie[-1]["czesci"]:
                        linie[-1]["czesci"].append(" ")
                    continue
                linie[-1]["czesci"].append(t)
                n = len(t.strip())
                linie[-1]["razem"] += n
                if gruby:
                    linie[-1]["grube"] += n
            elif isinstance(d, Tag):
                nazwa = d.name.lower()
                if nazwa == "br":
                    nowa("punkt" if w_li else "akapit")
                elif re.fullmatch(r"h[1-6]", nazwa):
                    nowa("naglowek")
                    idz(d, True, False)
                    nowa()
                elif nazwa == "li":
                    nowa("punkt")
                    idz(d, False, True)
                    nowa()
                elif nazwa in BLOKOWE:
                    nowa("punkt" if w_li and nazwa in ("p", "div") else "akapit")
                    idz(d, gruby, w_li)
                    nowa()
                else:
                    idz(d, gruby or nazwa in ("strong", "b"), w_li)

    idz(soup.body or soup, False, False)
    wynik: list[tuple[str, str]] = []
    for l in linie:
        t = czysc("".join(l["czesci"]))
        if not t or not re.search(r"\w", t):
            continue
        rodzaj = l["rodzaj"]
        m = re.match(r"^[•●▪‣◦·✓✔➤►\-–*]\s+(.*)", t)
        if m:
            rodzaj, t = "punkt", m.group(1).strip()
        elif rodzaj == "akapit" and len(t) <= 110 and (
                l["grube"] >= 0.85 * max(1, l["razem"]) or (t.endswith(":") and len(t) <= 80)):
            rodzaj = "naglowek"
        wynik.append((rodzaj, t))
    return wynik


def tekst_z_html(kod_html: str) -> str:
    return "\n".join(("• " if r == "punkt" else "") + t for r, t in bloki(kod_html))


def skroc(s: str, n: int) -> str:
    s = czysc(s)
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def do_nazwy_pliku(x: str) -> str:
    x = x.translate(str.maketrans({"ł": "l", "Ł": "L"}))
    x = "".join(c for c in unicodedata.normalize("NFKD", x) if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]+", "_", x).strip("_")[:40].strip("_")


def poczatek_cv(kto: str) -> str:
    """Od tego zaczyna się nazwa każdego CV z aplikacji i zwykle też nazwa CV zapisanego na koncie w portalu."""
    return f"CV_{do_nazwy_pliku(kto)}_"


def ten_plik(napis: str, nazwa: str, kto: str) -> bool:
    """Czy napis ze strony mówi o tym pliku. Portal może skrócić długą nazwę, ale wtedy musi być widać początek nazwy firmy,
    bo samo „CV_Imię_Nazwisko” pasuje też do CV z konta."""
    od = len(poczatek_cv(kto)) + 4
    return nazwa in napis or any(len(p) >= od and nazwa.startswith(p) for p in re.findall(r"[^\s…]+(?=…|\.\.\.)", napis))
