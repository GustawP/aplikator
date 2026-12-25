"""Krótka wiadomość do formularza albo e-maila, z faktów z Master CV."""
from __future__ import annotations

import re

from .mastercv import MasterCV, t
from .oferta import Oferta
from .text import czysc

# Drugi argument obok głównego, gdy w master_cv.yaml nie ma dla tego stanowiska wpisu w atuty_drugie
_DRUGI = {"helpdesk": "backend", "dane": "ml", "ml": "backend", "backend": "qa", "qa": "backend", "it": "backend",
          "finanse": "administracja", "analizy": "administracja", "administracja": "finanse"}


def temat(o: Oferta, m: MasterCV, jezyk: str) -> str:
    return f"{'Aplikacja' if jezyk == 'pl' else 'Application'}: {czysc(o.tytul)} – {m.kto}"


_NAUKA = {"pl": ("Z ogłoszenia nie znam jeszcze: ", ". Chcę się tego nauczyć i jestem gotów zacząć od razu."),
          "en": ("I have not worked with ", " yet, and I am ready to start learning right away.")}


def dopisz_nauke(tresc: str, nazwa: str, jezyk: str) -> str:
    """Dodaje do gotowej wiadomości, czego chcesz się nauczyć, nie ruszając reszty."""
    pocz, kon = _NAUKA[jezyk]
    if pocz in tresc and kon in tresc:
        a = tresc.index(pocz) + len(pocz)
        b = tresc.index(kon, a)
        lista = [x.strip() for x in tresc[a:b].split(",") if x.strip()]
        return tresc if nazwa in lista else tresc[:a] + ", ".join(lista + [nazwa]) + tresc[b:]
    akapity = tresc.split("\n\n")
    # przed akapitem o dostępności, a gdy go nie ma, przed podpisem
    i = next((n for n, x in enumerate(akapity) if x.startswith(("Mogę zacząć", "I can start"))), max(1, len(akapity) - 1))
    return "\n\n".join(akapity[:i] + [pocz + nazwa + kon] + akapity[i:])


_PODPIS = re.compile(r"^(pozdrawiam|z poważaniem|z wyrazami szacunku|łączę wyrazy szacunku|(kind |best |warm )?regards|yours (sincerely|faithfully|truly)|sincerely|\+?[\d ()-]{9,}|\S+@\S+)[,.!]?$", re.I)


def podpis(m: MasterCV, jezyk: str) -> str:
    return ("Pozdrawiam" if jezyk == "pl" else "Kind regards,") + f"\n{m.kto}\n{m.d['osoba']['telefon']}"


def z_szablonu(tresc: str, m: MasterCV) -> bool:
    """Czy tę wiadomość ułożyły reguły, a nie model: poznaje po zdaniu „wstep” z Master CV."""
    return any(t(m.d["wstep"], j) in tresc for j in ("pl", "en"))


def bez_podpisu(tresc: str, m: MasterCV) -> str:
    """Wiadomość bez zakończenia, które napisał model, w zwykłych akapitach."""
    linie = [x.strip() for x in (tresc or "").replace("\r", "").split("\n")]
    while linie and (not linie[-1] or _PODPIS.match(linie[-1]) or linie[-1].rstrip(",.!").lower() == m.kto.lower()):
        linie.pop()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linie)).strip()


def z_dostepnoscia(tresc: str, jezyk: str) -> str:
    """Dopisuje, od kiedy możesz pracować, jeśli model o tym nie napisał albo to zdanie wypadło."""
    if re.search(r"od zaraz|dostępn|pełn\w* etat|available|immediately|right away|full[ -]time", tresc, re.I):
        return tresc
    return tresc + "\n\n" + ("Mogę zacząć od zaraz i pracować do pełnego etatu." if jezyk == "pl" else "I can start immediately and work up to full time.")


# --- limit znaków w formularzu ---
LIMIT_PRACUJ = 500          # pole „Wiadomość do pracodawcy” na Pracuj.pl

_DOSTEPNOSC = re.compile(r"od zaraz|dostępn|etat|available|immediately|right away|full[ -]time", re.I)
_TELEFON = re.compile(r"\n\+?\d[\d ()-]{7,}\d\s*$")
_ZDANIE = re.compile(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„\"])")


def limit(rodzaj: str) -> int:
    return LIMIT_PRACUJ if rodzaj == "pracuj" else 0


def dlugosc(tresc: str) -> int:
    """Liczba znaków tak, jak liczą ją formularze: nowy wiersz to dwa."""
    return len(tresc) + tresc.count("\n")


def zmiesc(tresc: str, maks: int) -> str:
    """Skraca wiadomość do limitu: najpierw telefon (jest w formularzu), potem zdania od końca.
    Zostają powitanie, stanowisko, dostępność i podpis."""
    if not maks or dlugosc(tresc) <= maks:
        return tresc
    akapity = [_ZDANIE.split(a) for a in _TELEFON.sub("", tresc).split("\n\n")]
    # „Jr. Developer” w nazwie stanowiska to nie koniec zdania
    for a in akapity:
        while (n := next((i for i, z in enumerate(a[:-1]) if z.count("„") > z.count("”")), None)) is not None:
            a[n:n + 2] = [f"{a[n]} {a[n + 1]}"]
    cale = lambda: "\n\n".join(" ".join(a) for a in akapity if a)
    pierwsze = next((i for i, a in enumerate(akapity[1:], 1) if a), 0)
    while dlugosc(cale()) > maks:
        usun = [(i, j) for i, a in enumerate(akapity[:-1]) for j, z in enumerate(a) if i and (i, j) != (pierwsze, 0) and not _DOSTEPNOSC.search(z)]
        nauka = [x for x in usun if akapity[x[0]][x[1]].startswith((_NAUKA["pl"][0], _NAUKA["en"][0], "Chcę się tego nauczyć"))]
        if not usun:
            break
        i, j = (nauka or usun)[-1]
        del akapity[i][j]
    return cale()


def napisz(o: Oferta, m: MasterCV, jezyk: str, kategoria: str, maks: int = 0) -> str:
    kat = kategoria if kategoria in m.d["atuty"] else "analizy" if kategoria == "inne" else "it"
    pierwszy = t(m.d["atuty"][kat], jezyk)
    drugi = t((m.d.get("atuty_drugie") or {}).get(kat) or m.d["atuty"][_DRUGI.get(kat, "administracja")], jezyk)
    ogl = " ".join(o.sekcje.get("wymaga", []) + o.sekcje.get("mile_widziane", []) + o.technologie).lower()
    nauka = [x for x in m.do_nauki if x.lower() in ogl][:3]
    zdanie_o_nauce = [", ".join(nauka).join(_NAUKA[jezyk])] if nauka else []
    tytul, pl = czysc(o.tytul), jezyk == "pl"

    def wstep(nazwa: str) -> str:
        return f"Dzień dobry,\n\naplikuję na stanowisko „{nazwa}”. {t(m.d['wstep'], 'pl')}" if pl else f"Dear Hiring Team,\n\nI am applying for the {nazwa} position. {t(m.d['wstep'], 'en')}"
    moge = "Mogę zacząć od zaraz i pracować do pełnego etatu." if pl else "I can start immediately and work up to full time."
    rozmowa = " Chętnie opowiem więcej na rozmowie." if pl else " I would be glad to tell you more in an interview."
    pelny, krotki = podpis(m, jezyk), podpis(m, jezyk).rsplit("\n", 1)[0]
    krotszy_tytul = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", tytul).strip() or tytul
    # Od najpełniejszej do najkrótszej. Zdanie o nauce jest tylko wtedy, gdy klikniesz „Chcę się nauczyć”, więc wygrywa z drugim atutem
    warianty = [[wstep(tytul), f"{pierwszy} {drugi}", *zdanie_o_nauce, moge + rozmowa, pelny], [wstep(tytul), f"{pierwszy} {drugi}", *zdanie_o_nauce, moge, krotki],
                [wstep(tytul), pierwszy, *zdanie_o_nauce, moge, krotki], [wstep(krotszy_tytul), pierwszy, *zdanie_o_nauce, moge, krotki],
                [wstep(tytul), pierwszy, moge, krotki], [wstep(krotszy_tytul), pierwszy, moge, krotki],
                *([wstep(krotszy_tytul[:n].rsplit(" ", 1)[0]), pierwszy, moge, krotki] for n in (90, 70, 50))]
    teksty = ["\n\n".join(w) for w in warianty]
    return next((x for x in teksty if not maks or dlugosc(x) <= maks), teksty[-1])
