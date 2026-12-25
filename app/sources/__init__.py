"""Źródła ofert. Nowe źródło = nowy plik w tym katalogu z klasą dziedziczącą po Zrodlo."""
from __future__ import annotations

import importlib
import pkgutil

from .baza import Zrodlo, zarejestrowane

# Najpierw portale z formularzem, który aplikacja wysyła sama: przy powtórkach na liście zostaje oferta znaleziona wcześniej
_NAJPIERW = ("pracuj", "firmy", "justjoin", "rocketjobs", "linkedin")


def wszystkie() -> dict[str, type[Zrodlo]]:
    for m in pkgutil.iter_modules(__path__):
        if m.name != "baza":
            importlib.import_module(f"{__name__}.{m.name}")
    kolejnosc = sorted(zarejestrowane, key=lambda k: _NAJPIERW.index(k) if k in _NAJPIERW else len(_NAJPIERW))
    return {k: zarejestrowane[k] for k in kolejnosc}
