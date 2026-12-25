"""Master CV: wczytywanie, słownictwo i odpowiedzi o doświadczenie według dziedzin."""
from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml

from .text import czysc, norm, slowa, ten_sam_rdzen


def t(x: Any, jezyk: str) -> str:
    """Tekst w danym języku; wartości bez podziału na języki są wspólne."""
    if isinstance(x, dict):
        return czysc(x.get(jezyk) or x.get("pl") or next(iter(x.values()), ""))
    return czysc(str(x))


class MasterCV:
    def __init__(self, plik: Path, umiejetnosci: dict[str, str] | None = None):
        self.d: dict[str, Any] = yaml.safe_load(plik.read_text(encoding="utf-8"))
        # {"Power BI": "znam", "Docker": "ucze_sie"}: Twoje własne odpowiedzi z aplikacji
        self.dodane = umiejetnosci or {}

    @property
    def kto(self) -> str:
        return czysc(self.d["osoba"]["imie_nazwisko"])

    @property
    def znane(self) -> list[str]:
        return [k for k, v in self.dodane.items() if v == "znam"]

    @property
    def do_nauki(self) -> list[str]:
        return [k for k, v in self.dodane.items() if v == "ucze_sie"]

    def _wszystkie_teksty(self, x: Any = None) -> list[str]:
        x = self.d if x is None else x
        if isinstance(x, dict):
            return [s for k, v in x.items() if k not in ("tagi", "id", "waga", "poziom", "rozpoznaj", "przyklad", "autor_zdan") for s in self._wszystkie_teksty(v)]
        if isinstance(x, list):
            return [s for v in x for s in self._wszystkie_teksty(v)]
        return [str(x)]

    @cached_property
    def slownik(self) -> set[str]:
        """Wszystkie słowa z Master CV w obu językach i z umiejętności, które sam potwierdziłeś."""
        w = set(slowa(" ".join(self._wszystkie_teksty() + self.znane)))
        # „JPK_FA” oznacza też, że znasz JPK, a „ASP.NET” że .NET
        return w | {c for x in w for c in re.split(r"[_/-]", x) if len(c) > 2} | ({".net"} if "asp.net" in w else set())

    def zna(self, termin: str) -> bool:
        """Czy każde znaczące słowo terminu jest w Master CV."""
        w = [x for x in slowa(termin) if len(x) > 1 or x in ("c", "r")]
        return bool(w) and all(x in self.slownik or any(ten_sam_rdzen(x, z) for z in self.slownik) for x in w)

    @cached_property
    def po_id(self) -> dict[str, dict[str, Any]]:
        """Każdy punkt, który może trafić do CV, pod swoim identyfikatorem."""
        wyn: dict[str, dict[str, Any]] = {"podsumowanie": self.d["podsumowanie"]}
        for r in self.d["doswiadczenie"] + self.d["projekty"]:
            for p in r["punkty"]:
                wyn[p["id"]] = p
        for s in self.d["ze_studiow"] + self.d["organizacyjne"]:
            wyn[s["id"]] = s
        return wyn

    def tekst(self, ident: str, jezyk: str) -> str:
        p = self.po_id.get(ident)
        return t(p, jezyk) if p else ""

    # --- Pytania w formularzach o doświadczenie ---
    def dziedzina(self, pytanie: str) -> dict[str, Any] | None:
        w_pyt = slowa(pytanie)
        naj, dl = None, 0
        for d in self.d["doswiadczenie_wg_dziedzin"]:
            for s in d["slowa"]:
                w = slowa(s)
                # Słowa klucza muszą wystąpić obok siebie, w dowolnej odmianie: „wsparcie IT” pasuje do „we wsparciu IT”
                jest = any(all(x == y or ten_sam_rdzen(x, y) or (len(x) > 5 and y.startswith(x)) for x, y in zip(w, w_pyt[i:i + len(w)]))
                           for i in range(len(w_pyt) - len(w) + 1))
                if w and jest and len(s) > dl:
                    naj, dl = d, len(s)
        return naj


_ZERO = re.compile(r"\b(brak|nie mam|none|no experience|bez doswiadczenia|zero)\b|^0( lat| years)?$|^nie$|^no$")


def przedzial(opcja: str) -> tuple[float, float] | None:
    """'1-2 lata' -> (1, 2), 'do 1 roku' -> (0, 1), 'powyżej 3 lat' -> (3, 99). None, gdy to nie przedział."""
    n = norm(opcja)
    if _ZERO.search(n):
        return (0, 0)
    mies = "mies" in n or "month" in n
    dz = 12.0 if mies else 1.0
    liczby = [float(x.replace(",", ".")) / dz for x in re.findall(r"\d+(?:[.,]\d+)?", n)]
    if re.search(r"\b(do|ponizej|mniej niz|less than|up to|under|<)\b|^<", n) and len(liczby) == 1:
        return (0, liczby[0])
    if re.search(r"\b(powyzej|ponad|wiecej niz|more than|over|od|at least|min)\b|\+|^>", n) and len(liczby) == 1:
        return (liczby[0], 99)
    if len(liczby) >= 2:
        return (liczby[0], liczby[1])
    if len(liczby) == 1:
        return (liczby[0], liczby[0])
    return None


def odpowiedz_o_doswiadczenie(m: MasterCV, pytanie: str, opcje: list[str], jezyk: str) -> str:
    """Odpowiedź według listy „Doświadczenie według dziedzin”. Pusta, gdy dziedziny na niej nie ma."""
    d = m.dziedzina(pytanie)
    if not d:
        return ""
    if not opcje:
        skad = t(d["skad"], jezyk)
        if d["poziom"] == "rok":
            return f"Ponad rok: {skad}" if jezyk == "pl" else f"Over a year: {skad}"
        return skad[0].upper() + skad[1:]
    if {norm(o) for o in opcje} <= {"tak", "nie", "yes", "no"}:
        return next(o for o in opcje if norm(o) in ("tak", "yes"))
    zakresy = [(o, przedzial(o)) for o in opcje]
    zakresy = [(o, z) for o, z in zakresy if z and z[1] > 0]
    if not zakresy:
        return ""
    if d["poziom"] == "rok":
        # co najmniej rok: przedział, który zaczyna się od roku (np. 1-2 lata)
        pasuje = [(o, z) for o, z in zakresy if z[0] <= 1 < z[1]] or [(o, z) for o, z in zakresy if z[0] <= 1 <= z[1]]
        return pasuje[0][0] if pasuje else ""
    # projekty i krótki staż: najniższy przedział powyżej zera
    return min(zakresy, key=lambda x: (x[1][0], x[1][1]))[0]
