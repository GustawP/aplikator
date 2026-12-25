"""OLX Praca: publiczne API wyszukiwarki."""
from __future__ import annotations

from typing import Any, Iterator
from urllib.parse import urlencode

from ..oferta import Oferta
from ..text import bloki, czysc
from .baza import Zrodlo, uzupelnij_z_blokow

_UMOWY = {"zlecenie": "umowa zlecenie", "practice": "umowa o staż / praktyki", "part": "umowa o pracę", "contract": "umowa o pracę",
          "selfemployment": "samozatrudnienie", "other": "inna"}


def z_pozycji(x: dict[str, Any]) -> Oferta:
    par = {p.get("key"): p.get("value") or {} for p in x.get("params") or []}
    miejsce = x.get("location") or {}
    miasto = czysc((miejsce.get("city") or {}).get("name"))
    dzielnica = czysc((miejsce.get("district") or {}).get("name"))
    umowa = par.get("agreement") or {}
    klucze = umowa.get("key") if isinstance(umowa.get("key"), list) else [umowa.get("key")] if umowa.get("key") else []
    nazwy = [n.strip().lower() for n in str(umowa.get("label") or "").split(",") if n.strip()]
    pensja = par.get("salary") or {}
    stawka = ""
    if pensja.get("from") or pensja.get("to"):
        od, do = pensja.get("from"), pensja.get("to")
        stawka = (f"{od}–{do}" if od and do and od != do else f"{od or do}") + " zł / " + ("godz." if pensja.get("type") == "hourly" else "mies.")
    tryb = czysc((par.get("workplace") or par.get("remote_work") or {}).get("label"))
    o = Oferta(url=x["url"], portal_id=str(x["id"]), zrodlo="olx", tytul=czysc(x.get("title")),
               firma=czysc((x.get("user") or {}).get("company_name") or (x.get("user") or {}).get("name")),
               lokalizacja=", ".join(y for y in (miasto, dzielnica) if y), tryb=tryb.lower(), zdalna="zdaln" in tryb.lower() and "hybryd" not in tryb.lower(),
               umowa=[_UMOWY.get(k, k) for k in klucze if k] or nazwy, stawka=stawka,
               wymiar=[czysc((par.get("type") or {}).get("label")).lower()] if par.get("type") else [],
               opublikowano=x.get("created_time") or "", wygasa=x.get("valid_to_time") or "")
    if not x.get("business"):
        o.fakty["ogloszeniodawca"] = "osoba prywatna"
    return uzupelnij_z_blokow(o, bloki(x.get("description") or ""))


class Olx(Zrodlo):
    klucz, nazwa = "olx", "OLX Praca"

    def lista(self) -> Iterator[Oferta]:
        widziane: set[str] = set()
        for q in self.ust.get("zapytania") or []:
            # 4 = Praca, 2 = mazowieckie, 17871 = Warszawa
            u = "https://www.olx.pl/api/v1/offers/?" + urlencode({"offset": 0, "limit": 40, "category_id": 4, "region_id": 2, "city_id": 17871,
                                                                  "query": q, "sort_by": "created_at:desc"})
            for x in self.pob.json(u).get("data") or []:
                if str(x.get("id")) not in widziane:
                    widziane.add(str(x.get("id")))
                    yield z_pozycji(x)

    def szczegoly(self, o: Oferta) -> Oferta:
        return o  # lista podaje już pełną treść
