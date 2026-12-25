"""Model oferty wspólny dla wszystkich źródeł."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .text import norm, slowa

_SMIECI = re.compile(r"^(utm_.*|trk|trackingid|refid|position|pagenum|feedid|gclid|fbclid|s|sug|searchid|ref|source|src|originalsubdomain)$", re.I)


def kanoniczny(url: str) -> str:
    """Ten sam adres bez parametrów śledzących i końcowego ukośnika."""
    cz = urlsplit((url or "").strip())
    host = cz.netloc.lower()
    if host.endswith("linkedin.com"):
        host = "www.linkedin.com"
        m = re.search(r"(\d{8,})", cz.path)
        if m:
            return f"https://{host}/jobs/view/{m.group(1)}"
    if host.endswith("pracuj.pl"):
        m = re.search(r"oferta,(\d+)", cz.path)
        if m:
            return f"https://www.pracuj.pl/praca/oferta,{m.group(1)}"
    if re.search(r"/job/[^/]+/\d+/?$", cz.path):          # SuccessFactors: numer oferty jest w ścieżce, reszta to śledzenie
        return f"https://{host}{cz.path.rstrip('/')}"
    q = [(k, v) for k, v in parse_qsl(cz.query, keep_blank_values=False) if not _SMIECI.match(k)]
    return urlunsplit((cz.scheme or "https", host, cz.path.rstrip("/") or "/", urlencode(sorted(q)), ""))


def adres_pracuj(url: str) -> str:
    """Adres, pod którym otwiera się oferta z Pracuj.pl, bez śledzenia. Dla innych stron pusty.
    Pod samym numerem („/praca/oferta,123”) portal pokazuje ogólną listę, a przed numerem przyjmuje dowolny napis."""
    m = re.match(r"https?://(?:[\w-]+\.)?pracuj\.pl/praca/(?:([^/?#]*),)?oferta,(\d+)", url or "", re.I)
    return f"https://www.pracuj.pl/praca/{m[1] or 'x'},oferta,{m[2]}" if m else ""


_PRAWNE = re.compile(r"\b(sp(olka)?|z|o\.?\s?o|oo|s\.?a\.?|sp\.?k\.?|ograniczona|odpowiedzialnoscia|akcyjna|komandytowa|"
                     r"polska|poland|polsce|polski|oddzial|group|grupa|gmbh|ltd|llc|inc|the|w|company|services?)\b\.?")


def klucz_firmy(firma: str) -> str:
    """'Robert Bosch Sp. z o.o.' i 'Bosch Polska' mają trafić pod podobny klucz."""
    f = re.sub(r"[^a-z0-9& ]", " ", norm(firma).replace("sp. z o.o.", " ").replace("s.a.", " "))
    f = re.sub(r"\b(robert|sp|z|o|oo|s|a|k|spolka|ograniczona|odpowiedzialnoscia|akcyjna|komandytowa|polska|poland|polsce|"
               r"polski|oddzial|group|grupa|gmbh|ltd|llc|inc|the|w|company)\b", " ", f)
    f = re.sub(r"\s+", " ", f).strip()
    return f or norm(firma)


def klucz_stanowiska(tytul: str) -> str:
    """Tytuł bez dopisków typu (k/m), form żeńskich i znaków."""
    t = norm(tytul)
    t = re.sub(r"\((?:[kmfdxin]|he|she|they|all genders|/|\s|,)+\)", " ", t)
    t = re.sub(r"\b(he/she/they|she/he/they|k/m|m/k|f/m|m/f|f/m/d|m/f/d)\b", " ", t)
    t = t.replace("stazysta / stazystka", "stazysta").replace("stazystka / stazysta", "stazysta").replace("stazystka/stazysta", "stazysta").replace("stazysta/stazystka", "stazysta")
    return re.sub(r"[^a-z0-9#+.]+", " ", t).strip()


def odcisk(firma: str, tytul: str, lokalizacja: str) -> str:
    miasto = "zdalnie" if re.search(r"\bzdaln|remote|home office", norm(lokalizacja)) and "warsz" not in norm(lokalizacja) else \
        ("warszawa" if re.search(r"warszaw|warsaw", norm(lokalizacja)) else norm(lokalizacja).split(",")[0])
    return hashlib.sha1(f"{klucz_firmy(firma)}|{klucz_stanowiska(tytul)}|{miasto}".encode()).hexdigest()[:20]


# Słowa, które nie odróżniają firm od siebie
_OGOLNE = set("bank consulting strategy services service solutions software technologies technology systems international global europe eastern partner partners "
              "digital center centre centrum business and i of for dla zoo".split())


def ta_sama_firma(a: str, b: str) -> bool:
    """'Alfatech' i 'Alfatech Strategy & Consulting', 'PUNKTY' i 'Program Partnerski Polska (PUNKTY)'."""
    sa, sb = ({w for w in klucz_firmy(x).split() if len(w) > 1 and w not in _OGOLNE} for x in (a, b))
    return bool(sa and sb and (sa <= sb or sb <= sa))


def wspolna_tresc(a: str, b: str) -> float | None:
    """Jaka część słów krótszego ogłoszenia jest też w dłuższym. None, gdy któregoś tekstu brakuje."""
    sa, sb = ({w for w in slowa(x) if len(w) > 3} for x in (a, b))
    if len(sa) < 25 or len(sb) < 25:
        return None
    return len(sa & sb) / min(len(sa), len(sb))


def to_samo_ogloszenie(firma_a: str, tresc_a: str, firma_b: str, tresc_b: str) -> bool:
    """Dla dwóch ofert o tym samym stanowisku: czy to jedno ogłoszenie z dwóch portali."""
    wsp = wspolna_tresc(tresc_a, tresc_b)
    if ta_sama_firma(firma_a, firma_b):
        return wsp is None or wsp >= 0.5
    return wsp is not None and wsp >= 0.85


def prawie_ten_sam_tytul(a: str, b: str) -> bool:
    """'Python Backend Developer' i 'Python Backend Developer (Junior +)'."""
    sa, sb = set(klucz_stanowiska(a).split()), set(klucz_stanowiska(b).split())
    return bool(sa and sb) and len(sa & sb) / min(len(sa), len(sb)) >= 0.99 and min(len(sa), len(sb)) >= 2


PUSTE_SEKCJE = {"wymaga": [], "mile_widziane": [], "oczekuje": [], "oferuje": []}


@dataclass
class Oferta:
    """Jedno ogłoszenie. Pola zostają puste, jeśli ogłoszenie ich nie podaje."""
    url: str
    tytul: str
    firma: str = ""
    lokalizacja: str = ""
    zrodlo: str = ""
    portal_id: str = ""
    tryb: str = ""                       # np. "praca hybrydowa"
    umowa: list[str] = field(default_factory=list)
    poziom: list[str] = field(default_factory=list)
    wymiar: list[str] = field(default_factory=list)
    stawka: str = ""
    opublikowano: str = ""               # ISO
    wygasa: str = ""                     # ISO
    zakonczona: bool = False
    zdalna: bool = False
    jezyk: str = ""
    kategoria_portalu: str = ""
    skrot: str = ""                      # krótki opis z listy
    tresc: str = ""                      # pełna treść ogłoszenia jako tekst
    sekcje: dict[str, list[str]] = field(default_factory=lambda: {k: [] for k in PUSTE_SEKCJE})
    fakty: dict[str, str] = field(default_factory=dict)   # godziny, start, dyspozycyjnosc, po_stazu...
    technologie: list[str] = field(default_factory=list)
    aplikuj: dict[str, str] = field(default_factory=dict)  # {"rodzaj": "pracuj|erecruiter|email|linkedin|strona", "adres": ...}
    ma_szczegoly: bool = False
    kategoria: str = ""                  # ustawia filtr, np. "helpdesk"

    @property
    def adres(self) -> str:
        return kanoniczny(self.url)

    @property
    def odcisk(self) -> str:
        return odcisk(self.firma, self.tytul, self.lokalizacja + (" zdalnie" if self.zdalna else ""))
