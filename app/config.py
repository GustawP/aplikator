"""Wczytywanie ustawień z config.yaml i .env."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

KATALOG = Path(__file__).resolve().parent.parent


class Config:
    """Ustawienia aplikacji. Klucze zagnieżdżone czyta się kropką: cfg.get("szukanie.godziny")."""

    def __init__(self, katalog: Path | None = None, dry_run: bool = False,
                 nadpisz: dict[str, Any] | None = None):
        self.katalog = Path(katalog or KATALOG)
        self.dry_run = dry_run
        for n in ("config", "master_cv"):       # pierwsze uruchomienie: dane przykładowej osoby, do podmiany na własne
            wzor = self.katalog / f"{n}.example.yaml"
            if wzor.exists() and not (self.katalog / f"{n}.yaml").exists():
                shutil.copy(wzor, self.katalog / f"{n}.yaml")
        plik = self.katalog / "config.yaml"
        self.dane: dict[str, Any] = yaml.safe_load(plik.read_text(encoding="utf-8")) if plik.exists() else {}
        for klucz, wartosc in (nadpisz or {}).items():
            self._ustaw(klucz, wartosc)

        env = self.katalog / ".env"
        if not env.exists() and (self.katalog / ".env.example").exists():
            shutil.copy(self.katalog / ".env.example", env)
        self._env = {k: v for k, v in dotenv_values(env).items() if v} if env.exists() else {}

        # Tryb próbny ma osobną bazę, żeby symulacje nie mieszały się z prawdziwą historią.
        self.dane_dir = self.katalog / "data" / ("proba" if dry_run else "")
        self.pdf_dir = self.dane_dir / "cv"
        self.profil_dir = self.dane_dir / "przegladarka"
        for d in (self.dane_dir, self.pdf_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.baza = self.dane_dir / "aplikator.db"

    def _ustaw(self, sciezka: str, wartosc: Any) -> None:
        d = self.dane
        *kroki, ostatni = sciezka.split(".")
        for k in kroki:
            d = d.setdefault(k, {})
        d[ostatni] = wartosc

    def get(self, sciezka: str, domyslnie: Any = None) -> Any:
        d: Any = self.dane
        for k in sciezka.split("."):
            if not isinstance(d, dict) or k not in d:
                return domyslnie
            d = d[k]
        return domyslnie if d is None else d

    def env(self, nazwa: str, domyslnie: str = "") -> str:
        """Zmienna systemowa ma pierwszeństwo przed plikiem .env."""
        return (os.environ.get(nazwa) or self._env.get(nazwa) or domyslnie).strip()

    # Skróty do ustawień używanych w wielu miejscach
    @property
    def port(self) -> int:
        """Tryb próbny ma osobny port, żeby nie otworzyć przez pomyłkę prawdziwej aplikacji działającej w tle."""
        return int(self.get("aplikacja.port", 8765)) + (1 if self.dry_run else 0)

    @property
    def przykladowe_dane(self) -> bool:
        """Pliki nadal opisują wymyśloną osobę, więc niczego nie wolno wysłać."""
        cv = self.katalog / "master_cv.yaml"
        return bool(self.get("dane.przyklad")) or cv.exists() and re.search(r"^przyklad:\s*true", cv.read_text(encoding="utf-8"), re.M) is not None

    @property
    def dane_osobowe(self) -> dict[str, str]:
        return self.get("dane", {}) or {}

    @property
    def haslo_poczty(self) -> str:
        return self.env("GMAIL_HASLO_APLIKACJI").replace(" ", "")

    @property
    def smtp_gotowy(self) -> bool:
        return bool(self.env("GMAIL_ADRES") and self.haslo_poczty)
