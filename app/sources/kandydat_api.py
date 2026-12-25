"""Just Join IT i RocketJobs: oba portale mają to samo publiczne API listy i szczegółów."""
from __future__ import annotations

from typing import Any, Callable, Iterator
from urllib.parse import urlencode

from ..oferta import Oferta
from ..pobieranie import BladPobierania, PotrzebnaInterwencja
from ..text import bloki, czysc
from .baza import Zrodlo, uzupelnij_z_blokow

_UMOWY = {"internship": "umowa o staż / praktyki", "mandate_contract": "umowa zlecenie", "permanent": "umowa o pracę",
          "b2b": "kontrakt B2B", "specific_task_contract": "umowa o dzieło"}
_TRYBY = {"remote": "praca zdalna", "hybrid": "praca hybrydowa", "office": "praca stacjonarna", "mobile": "praca mobilna"}
_POZIOMY = {"intern": "praktykant / stażysta", "junior": "junior", "mid": "mid", "senior": "senior", "manager": "menedżer", "c_level": "dyrektor"}


def _stawka(typy: list[dict[str, Any]]) -> str:
    for t in typy:
        if t.get("currencySource", "original") != "original":
            continue
        od, do, jedn = t.get("fromPerUnit") or t.get("from"), t.get("toPerUnit") or t.get("to"), str(t.get("unit") or "").lower()
        if od or do:
            j = {"hour": "godz.", "month": "mies.", "day": "dzień", "year": "rok"}.get(jedn, "")
            zakres = f"{_liczba(od)}–{_liczba(do)}" if od and do and od != do else _liczba(od or do)
            return f"{zakres} {'zł' if t.get('currency') == 'PLN' else t.get('currency', '')}" + (f" / {j}" if j else "")
    return ""


def _liczba(x: Any) -> str:
    x = float(x)
    return f"{x:,.0f}".replace(",", " ") if x == int(x) else f"{x:.2f}".replace(".", ",")


def _wspolne(o: Oferta, d: dict[str, Any]) -> Oferta:
    typy = d.get("employmentTypes") or []
    o.umowa = list(dict.fromkeys(_UMOWY.get(t.get("type"), str(t.get("type"))) for t in typy))
    o.stawka = _stawka(typy)
    o.tryb = _TRYBY.get(d.get("workplaceType"), "")
    o.zdalna = d.get("workplaceType") == "remote"
    o.poziom = [_POZIOMY.get(d.get("experienceLevel"), str(d.get("experienceLevel") or ""))]
    miasta = [czysc(d.get("city"))] + [czysc(x.get("city")) for x in d.get("locations") or []]
    miasta = list(dict.fromkeys(m for m in miasta if m))
    o.lokalizacja = next((m for m in miasta if m.lower() == "warszawa"), miasta[0] if miasta else "")
    o.opublikowano, o.wygasa = d.get("publishedAt") or "", d.get("expiredAt") or ""
    o.technologie = [czysc(s.get("name")) for s in (d.get("requiredSkills") or []) + (d.get("niceToHaveSkills") or []) if s.get("name")]
    kat = d.get("category") or {}
    o.kategoria_portalu = str(kat.get("key") or "") or o.kategoria_portalu     # szczegóły jej nie podają
    return o


def _na_zleceniu(x: dict[str, Any]) -> bool:
    return any(t.get("type") == "mandate_contract" for t in x.get("employmentTypes") or [])


def _zdalna(x: dict[str, Any]) -> bool:
    return x.get("workplaceType") == "remote"


class _KandydatApi(Zrodlo):
    domena = ""
    sciezka = ""

    def _api(self, reszta: str) -> str:
        return f"https://{self.domena}/api/candidate-api/offers{reszta}"

    def _zapytania(self) -> list[tuple[dict[str, Any], Callable[[dict[str, Any]], bool], int]]:
        """(parametry, warunek na pozycję, ile najnowszych). Pierwsze zapytanie jest podstawowe, reszta dokłada oferty."""
        miasto = {"city": self.ust.get("miasto", "Warszawa"), "cityRadius": 30}
        junior = self.ust.get("junior_na_zleceniu", True)
        zdalnie = self.ust.get("zdalnie", True) and self.cfg.get("filtry.zdalnie", True)
        z = [({**miasto, "experienceLevels": "intern"}, lambda x: True, 400)]
        if junior:
            z.append(({**miasto, "experienceLevels": "junior"}, _na_zleceniu, 400))
        if zdalnie:
            z.append(({"experienceLevels": "intern"}, _zdalna, 300))
        if junior and zdalnie:
            z.append(({"experienceLevels": "junior"}, lambda x: _zdalna(x) and _na_zleceniu(x), 300))
        return z

    def _pozycje(self, parametry: dict[str, Any], maks: int) -> Iterator[dict[str, Any]]:
        od, razem = 0, 1
        while od < min(razem, maks):
            q = urlencode({"from": od, "itemsCount": 100, **parametry, "sortBy": "publishedAt", "orderBy": "descending"})
            d = self.pob.json(self._api("?" + q))
            pozycje = d.get("data") or []
            razem = int((d.get("meta") or {}).get("totalItems") or 0)
            yield from pozycje
            if not pozycje:
                break
            od += len(pozycje)

    def lista(self) -> Iterator[Oferta]:
        widziane: set[str] = set()
        for nr, (parametry, warunek, maks) in enumerate(self._zapytania()):
            try:
                for x in self._pozycje(parametry, maks):
                    if not x.get("slug") or x["slug"] in widziane or not warunek(x):
                        continue
                    widziane.add(x["slug"])
                    o = Oferta(url=f"https://{self.domena}/{self.sciezka}/{x['slug']}", tytul=czysc(x.get("title")).lstrip("# "),
                               firma=czysc(x.get("companyName")), zrodlo=self.klucz, portal_id=x["slug"])
                    yield _wspolne(o, x)
            except PotrzebnaInterwencja:
                raise
            except BladPobierania as e:
                if nr == 0:
                    raise
                self.uwagi.append(f"{self.nazwa}: dodatkowe zapytanie nie przeszło ({e})")

    def szczegoly(self, o: Oferta) -> Oferta:
        return ze_szczegolow(o, self.pob.json(self._api("/" + o.portal_id)))


def ze_szczegolow(o: Oferta, d: dict[str, Any]) -> Oferta:
    _wspolne(o, d)
    o.zakonczona = d.get("isActive") is False
    if d.get("applyUrl"):
        o.aplikuj = {"rodzaj": "strona", "adres": d["applyUrl"]}
    return uzupelnij_z_blokow(o, bloki(d.get("body") or ""))


class JustJoin(_KandydatApi):
    klucz, nazwa, domena, sciezka = "justjoin", "Just Join IT", "justjoin.it", "job-offer"


class RocketJobs(_KandydatApi):
    klucz, nazwa, domena, sciezka = "rocketjobs", "RocketJobs", "rocketjobs.pl", "oferta-pracy"
