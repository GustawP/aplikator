"""Kto napisał tekst, który pójdzie do firmy: model językowy (Gemini, Claude, GPT), automat czy Ty.

Automat niczego nie pisze, tylko wybiera i układa gotowe zdania z Master CV. Podpis liczy się dla każdego fragmentu osobno:
„model” to tekst inny niż zdanie z Master CV, „ty” to Twoja poprawka, a wszystko pozostałe jest od automatu.
"""
from __future__ import annotations

from typing import Any

from . import cv as cvmod
from . import wiadomosc as wmod
from .mastercv import MasterCV

NAZWY = {"gemini": "Gemini", "anthropic": "Claude", "openai": "GPT"}


def _fragmenty(doc: dict[str, Any], m: MasterCV) -> dict[str, str]:
    """Podsumowanie i punkty CV. Umiejętności, kursy i studia zawsze układa automat."""
    return {x["src"]: x["tekst"] for x in cvmod.teksty(doc) if x["src"] in m.po_id or x["src"] == "podsumowanie"}


def ustal(doc: dict[str, Any], wiadomosc_modelu: bool, m: MasterCV, kategoria: str, dostawca: str, powod: str = "") -> dict[str, Any]:
    """Podpisy dla świeżo ułożonej paczki."""
    kto = {src: "model" for src, tekst in _fragmenty(doc, m).items() if tekst != cvmod.wzorzec(src, m, doc["jezyk"], kategoria)}
    if wiadomosc_modelu:
        kto["wiadomosc"] = "model"
    return {"model": NAZWY.get(dostawca, "model językowy"), "kto": kto, "powod": powod}


def z_gotowej(p: dict[str, Any], m: MasterCV, kategoria: str, dostawca: str) -> dict[str, Any]:
    """Podpisy dla paczki z wersji, które ich jeszcze nie zapisywały."""
    a = ustal(p["cv"], p["autor"] == "llm" and not wmod.z_szablonu(p["wiadomosc"], m), m, kategoria, dostawca)
    if p["autor"] == "edycja":              # nie wiadomo, co zmienił model, a co Ty, więc liczy się ostatnia ręka
        a["kto"] = {k: "ty" for k in a["kto"]}
        if not wmod.z_szablonu(p["wiadomosc"], m):
            a["kto"]["wiadomosc"] = "ty"
    return a


def po_edycji(a: dict[str, Any], zmienione: list[str]) -> dict[str, Any]:
    return {**a, "kto": {**a.get("kto", {}), **{k: "ty" for k in zmienione}}}


def skrot(p: dict[str, Any], m: MasterCV) -> dict[str, Any]:
    """Na listę i do podglądu: kto napisał wiadomość i podsumowanie, a przy punktach CV ile jest czyich."""
    a = p.get("autorzy") or {}
    kto, punkty = a.get("kto", {}), [src for src in _fragmenty(p["cv"], m) if src != "podsumowanie"]
    ile = lambda czyje: sum(kto.get(src) == czyje for src in punkty)
    return {"model": a.get("model", ""), "zdania": m.d.get("autor_zdan", ""), "wiadomosc": kto.get("wiadomosc", "automat"), "podsumowanie": kto.get("podsumowanie", "automat"),
            "punkty": {"model": ile("model"), "ty": ile("ty"), "automat": len(punkty) - ile("model") - ile("ty")}}
