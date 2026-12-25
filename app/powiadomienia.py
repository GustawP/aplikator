"""Powiadomienia: Telegram, Discord i log w konsoli. Ta sama wiadomość idzie wszystkimi włączonymi kanałami."""
from __future__ import annotations

import logging

import httpx

from .config import Config

log = logging.getLogger("aplikator.powiadomienia")


def kanaly_telefonu(cfg: Config) -> list[str]:
    """Które kanały mają w .env komplet danych."""
    return [n for n, klucze in (("Telegram", ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID")), ("Discord", ("DISCORD_WEBHOOK",))) if all(cfg.env(k) for k in klucze)]


def powiadom(cfg: Config, tekst: str) -> list[str]:
    """Zwraca listę kanałów, którymi poszło powiadomienie. Błąd kanału nie zatrzymuje aplikacji."""
    log.info("POWIADOMIENIE: %s", tekst.replace("\n", " / "))
    kanaly = ["konsola"]
    tg, chat, dc = cfg.env("TELEGRAM_TOKEN"), cfg.env("TELEGRAM_CHAT_ID"), cfg.env("DISCORD_WEBHOOK")
    if tg and chat:
        try:
            httpx.post(f"https://api.telegram.org/bot{tg}/sendMessage", json={"chat_id": chat, "text": tekst[:4000], "disable_web_page_preview": True},
                       timeout=15).raise_for_status()
            kanaly.append("telegram")
        except httpx.HTTPError as e:
            log.warning("Telegram nie przyjął wiadomości: %s", type(e).__name__)   # bez adresu, bo zawiera token
    if dc:
        try:
            httpx.post(dc, json={"content": tekst[:1900]}, timeout=15).raise_for_status()
            kanaly.append("discord")
        except httpx.HTTPError as e:
            log.warning("Discord nie przyjął wiadomości: %s", type(e).__name__)
    return kanaly
