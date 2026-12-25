"""Facebook: posty z wybranych grup. Domyślnie wyłączone.

Czyta tylko to, co widzisz w grupie po zalogowaniu w oknie aplikacji. Nie loguje się samo i nie zna hasła.
"""
from __future__ import annotations

import re
from typing import Iterator

from ..filtry import KATEGORIE, STAZ
from ..oferta import Oferta
from ..pobieranie import BladPobierania, PotrzebnaInterwencja
from ..text import bloki, czysc, norm, skroc
from .baza import Zrodlo, uzupelnij_z_blokow


def post_na_oferte(html: str, url: str, grupa: str) -> Oferta | None:
    """Post staje się ofertą, gdy mówi o stażu, praktykach albo zleceniu w interesującej branży."""
    bl = bloki(html)
    tekst = " ".join(t for _, t in bl)
    n = norm(tekst)
    if len(n) < 60 or not (STAZ.search(n) or "zleceni" in n):
        return None
    if not any(re.search(w, n) for _, w, _ in KATEGORIE.values()):
        return None
    if re.search(r"\b(szukam (pracy|stazu|praktyk)|poszukuje (pracy|stazu|praktyk))\b", n):
        return None     # ktoś szuka pracy, a nie pracownika
    pierwszy = next((t for _, t in bl if STAZ.search(norm(t)) or "zleceni" in norm(t)), bl[0][1])
    o = Oferta(url=url, tytul=skroc(pierwszy, 90), firma=f"Grupa: {grupa}", zrodlo="facebook",
               lokalizacja="Warszawa" if re.search("warsz", n) else ("zdalnie" if re.search(r"\bzdaln", n) else ""))
    o.zdalna = o.lokalizacja == "zdalnie"
    return uzupelnij_z_blokow(o, bl)


class Facebook(Zrodlo):
    klucz, nazwa = "facebook", "Grupy na Facebooku"

    def lista(self) -> Iterator[Oferta]:
        grupy = self.ust.get("grupy") or []
        if not grupy:
            self.uwagi.append("Facebook: dopisz grupy w config.yaml (zrodla.facebook.grupy)")
            return
        s = self.pob._przegladarka()
        for adres in grupy:
            try:
                s.goto(adres, wait_until="domcontentloaded", timeout=45000)
                s.wait_for_timeout(3000)
                if s.locator("input[name=pass]").count():
                    raise PotrzebnaInterwencja("Facebook wymaga zalogowania w oknie aplikacji", adres)
                for _ in range(5):
                    s.mouse.wheel(0, 2500)
                    s.wait_for_timeout(1800)
                nazwa = czysc(s.title().split("|")[0])
                for a in s.locator("div[role=article]").all()[:40]:
                    link = a.locator("a[href*='/posts/'], a[href*='/permalink/']").first
                    u = (link.get_attribute("href") if link.count() else "") or ""
                    o = post_na_oferte(a.inner_html(), u.split("?")[0], nazwa) if u else None
                    if o:
                        yield o
            except PotrzebnaInterwencja:
                raise
            except Exception as e:
                raise BladPobierania(f"Facebook: nie udało się odczytać grupy {adres} ({type(e).__name__})") from e

    def szczegoly(self, o: Oferta) -> Oferta:
        return o
