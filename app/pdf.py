"""Zamiana HTML na PDF w przeglądarce działającej w osobnym wątku.

Używa zainstalowanego Chrome albo Edge, więc na Windowsie nie trzeba nic doinstalowywać.
"""
from __future__ import annotations

import base64
import io
import logging
import queue
import threading
import time
from concurrent.futures import Future
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pypdf import PdfReader

log = logging.getLogger("aplikator.pdf")
_TU = Path(__file__).resolve().parent
_env = Environment(loader=FileSystemLoader(_TU / "szablony"), autoescape=select_autoescape(["html"]))


# Pole druku A4 po odjęciu marginesów z szablonu, w pikselach CSS (96 na cal)
SZEROKOSC_STRONY = round((210 - 30) * 96 / 25.4)
WYSOKOSC_STRONY = (297 - 20) * 96 / 25.4


@lru_cache(maxsize=1)
def _fonty() -> str:
    """Pełne kroje w jednym pliku. Podział na zestawy znaków rozrywał polskie litery przy odczycie PDF przez systemy ATS."""
    css = []
    for waga in (400, 600, 700):
        p = _TU / "szablony" / f"plex-{waga}.woff2"
        if p.exists():
            css.append(f'@font-face{{font-family:"Plex CV";font-weight:{waga};src:url(data:font/woff2;base64,{base64.b64encode(p.read_bytes()).decode()}) format("woff2")}}')
    return "\n".join(css)


class DrukarkaPDF:
    """Kolejka zadań dla jednej przeglądarki. Zadanie to HTML, wynik to bajty PDF."""

    def __init__(self) -> None:
        self._q: queue.Queue[tuple[str, str, Future] | None] = queue.Queue()
        self._w: threading.Thread | None = None
        self._blokada = threading.Lock()

    def drukuj(self, html: str, limit: float = 60) -> bytes:
        return self._zlec("pdf", html, limit)

    def miesci_sie(self, html: str, limit: float = 60) -> bool:
        """Szybki pomiar wysokości bez drukowania (z małym zapasem)."""
        return self._zlec("pomiar", html, limit) <= WYSOKOSC_STRONY - 3

    def _zlec(self, rodzaj: str, html: str, limit: float) -> Any:
        f: Future = Future()
        self._q.put((rodzaj, html, f))
        koniec = time.monotonic() + limit
        while True:
            with self._blokada:     # wątek mógł się właśnie zamknąć z bezczynności, wtedy zadanie przejmuje nowy
                if self._w is None or not self._w.is_alive():
                    self._w = threading.Thread(target=self._praca, name="pdf", daemon=True)
                    self._w.start()
            try:
                return f.result(timeout=1)
            except TimeoutError:
                if f.done() or time.monotonic() > koniec:
                    raise RuntimeError("Tworzenie PDF trwa za długo. Spróbuj jeszcze raz") from None

    def zamknij(self) -> None:
        if self._w and self._w.is_alive():
            self._q.put(None)
            self._w.join(timeout=10)

    def _praca(self) -> None:
        try:
            self._petla()
        except Exception as e:      # Playwright nie wstał: oddajemy błąd od razu, zamiast czekać na limit
            log.warning("Tworzenie PDF: %s", e)
            while not self._q.empty():
                z = self._q.get_nowait()
                if z and not z[2].done():
                    z[2].set_exception(RuntimeError(f"Nie udało się uruchomić przeglądarki do tworzenia PDF: {e}"))

    def _petla(self) -> None:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b: Any = None
            strona: Any = None
            blad: Exception | None = None
            for kanal in ("chrome", "msedge", None):
                try:
                    b = pw.chromium.launch(channel=kanal, headless=True)
                    break
                except Exception as e:
                    blad = e
            while True:
                try:
                    z = self._q.get(timeout=300)
                except queue.Empty:
                    break       # bezczynna przeglądarka się zamyka, następne zadanie uruchomi nową
                if z is None:
                    break
                rodzaj, html, f = z
                if b is None:
                    f.set_exception(RuntimeError(f"Brak przeglądarki do tworzenia PDF. Zainstaluj Chrome albo uruchom: playwright install chromium ({blad})"))
                    continue
                try:
                    if strona is None:
                        strona = b.new_page(viewport={"width": SZEROKOSC_STRONY, "height": 600})
                        strona.emulate_media(media="print")
                    strona.set_content(html, wait_until="load")
                    strona.evaluate("document.fonts.ready.then(() => true)")
                    if rodzaj == "pomiar":
                        f.set_result(strona.evaluate("document.body.getBoundingClientRect().height"))
                    else:
                        f.set_result(strona.pdf(prefer_css_page_size=True, print_background=True, tagged=True))
                except Exception as e:
                    strona = None
                    f.set_exception(e)
            if b:
                b.close()


DRUKARKA = DrukarkaPDF()


def html_cv(doc: dict[str, Any], rozmiar: float = 9.5, odstep: float = 3.2) -> str:
    from .cv import TYTULY
    return _env.get_template("cv.html").render(d=doc, tytuly=TYTULY[doc["jezyk"]], fonty=_fonty(), rozmiar=rozmiar, odstep=odstep)


def strony(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


def tekst_pdf(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
