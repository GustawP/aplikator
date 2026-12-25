"""Porządkowanie ogłoszenia i ocena dopasowania przez model językowy, z kontrolą, że nic nie zostało dopisane."""
from __future__ import annotations

import logging
from typing import Any

from .filtry import Wynik
from .llm import LISTA, LLM, TEKST, ZASADA_DANYCH, BladLLM, obiekt, opakuj
from .oferta import Oferta
from .text import czysc, norm, slowa, ten_sam_rdzen

log = logging.getLogger("aplikator.analiza")

_SCHEMAT = obiekt(wymaga=LISTA, mile_widziane=LISTA, obowiazki=LISTA, godziny=TEKST, dyspozycyjnosc=TEKST, start=TEKST, okres=TEKST,
                  oferuje=LISTA, po_stazu=TEKST, punkty={"type": "integer"}, pasuje={"type": "boolean"}, powod=TEKST, cytat=TEKST, ryzyka=LISTA)

_SYSTEM = f"""Porządkujesz ogłoszenie o staż, praktyki albo zlecenie. Szuka go: %s.
{ZASADA_DANYCH}
Zasady:
- Możesz tylko porządkować i skracać. Niczego nie dopisuj i nie zgaduj. Pisz w języku ogłoszenia, słowami z ogłoszenia.
- wymaga: wymagania obowiązkowe. mile_widziane: rzeczy dodatkowe. obowiazki: co się robi. oferuje: umowa, stawka, benefity, szkolenia.
- godziny, dyspozycyjnosc, start, okres, po_stazu: krótki fragment z ogłoszenia albo pusty tekst, jeśli ogłoszenie o tym nie mówi.
- Najwyżej 10 punktów na listę, każdy do 160 znaków.
- punkty 0-100: szansa na przyjęcie jest ważniejsza niż idealne dopasowanie. Plus za płatny staż, możliwość zostania w firmie i zaliczenie praktyk.
- pasuje=false tylko wtedy, gdy oferta na pewno nie jest dla niego: nie jest stażem, praktykami ani zleceniem, nie jest w Warszawie ani zdalna,
  wymaga lat doświadczenia zawodowego albo innego kierunku studiów. Brak znajomości narzędzia nie jest powodem. Podaj wtedy dosłowny cytat z ogłoszenia w polu cytat.
- ryzyka: najwyżej 3 krótkie uwagi po polsku, co może przeszkodzić."""


def ugruntowany(punkt: str, zrodlo_slowa: set[str]) -> bool:
    """Czy punkt da się znaleźć w ogłoszeniu: co najmniej 75% słów i wszystkie liczby."""
    w = [x for x in slowa(punkt) if len(x) > 3 or any(c.isdigit() for c in x)]
    if not w:
        return False
    traf = 0
    for x in w:
        jest = x in zrodlo_slowa or any(ten_sam_rdzen(x, z) for z in zrodlo_slowa)
        if any(c.isdigit() for c in x) and not jest:
            return False
        traf += jest
    return traf / len(w) >= 0.75


def uporzadkuj(o: Oferta, w: Wynik, llm: LLM) -> Wynik:
    """Uzupełnia sekcje i ocenę. Przy błędzie modelu zostaje wynik reguł."""
    if not llm.gotowy or len(o.tresc) < 80:
        return w
    try:
        d: dict[str, Any] = llm.json(_SYSTEM.replace("%s", getattr(llm, "kandydat", "student")), f"Stanowisko: {o.tytul}\nFirma: {o.firma}\nMiejsce: {o.lokalizacja} {o.tryb}\nUmowa: {', '.join(o.umowa) or 'nie podano'}\n\n" + opakuj(o.tresc), _SCHEMAT, prosty=True)
    except BladLLM as e:
        log.warning("%s: %s", o.tytul, e)
        return w
    zr = set(slowa(" ".join([o.tresc, o.tytul, *o.umowa, o.stawka, o.tryb])))
    for klucz, pole in (("wymaga", "wymaga"), ("mile_widziane", "mile_widziane"), ("oczekuje", "obowiazki"), ("oferuje", "oferuje")):
        czyste = [czysc(p) for p in d.get(pole) or [] if ugruntowany(p, zr)]
        # Model zastępuje wynik reguł tylko wtedy, gdy niczego nie zgubił
        if czyste and (not o.sekcje.get(klucz) or len(czyste) >= min(3, len(o.sekcje[klucz]))):
            o.sekcje[klucz] = czyste[:12]
    for k in ("godziny", "dyspozycyjnosc", "start", "okres", "po_stazu"):
        v = czysc(d.get(k))
        if v and ugruntowany(v, zr):
            o.fakty[k] = v
    if d.get("pasuje") is False and d.get("cytat") and norm(d["cytat"]) in norm(o.tresc):
        return Wynik(False, f"{czysc(d.get('powod'))[:160]} (ogłoszenie: „{czysc(d['cytat'])[:140]}”)", w.kategoria, w.priorytet)
    p = d.get("punkty")
    if isinstance(p, int) and 0 <= p <= 100:
        w.punkty = round((w.punkty + p) / 2)
    for r in (d.get("ryzyka") or [])[:3]:
        r = czysc(r)
        if r and len(w.ryzyka) < 4 and not any(norm(r)[:20] == norm(x)[:20] for x in w.ryzyka):
            w.ryzyka.append(r[:140])
    return w
