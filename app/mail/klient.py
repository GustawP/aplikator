"""Dostęp do skrzynki Gmail tylko do odczytu: Gmail API (OAuth, zakres readonly) albo IMAP z hasłem aplikacji."""
from __future__ import annotations

import base64
import email
import email.policy
import hashlib
import imaplib
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Iterator
from urllib.parse import urlencode

import httpx

from ..config import Config
from .klasyfikacja import Mail

log = logging.getLogger("aplikator.poczta")
ZAKRES = "https://www.googleapis.com/auth/gmail.readonly"
_MIES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class BladPoczty(Exception):
    pass


def _lokalnie(dt: datetime) -> str:
    return dt.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def _naglowek(x: Any) -> str:
    try:
        return str(make_header(decode_header(str(x or ""))))
    except (UnicodeDecodeError, LookupError, ValueError):
        return str(x or "")


def z_mime(surowe: bytes, ident: str, url: str) -> Mail:
    w = email.message_from_bytes(surowe, policy=email.policy.default)
    nazwa, adres = parseaddr(_naglowek(w.get("From")))
    try:
        czas = _lokalnie(parsedate_to_datetime(str(w.get("Date"))))
    except (TypeError, ValueError):
        czas = datetime.now().isoformat(timespec="seconds")
    tekst = html = ""
    for cz in w.walk():
        if cz.is_multipart() or cz.get_content_disposition() == "attachment":
            continue
        try:
            t = cz.get_content()
        except (LookupError, ValueError, KeyError):
            t = (cz.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if cz.get_content_type() == "text/plain" and not tekst:
            tekst = t
        elif cz.get_content_type() == "text/html" and not html:
            html = t
    return Mail(ident, czas, adres.lower(), nazwa, _naglowek(w.get("Subject")), tekst, html, url)


class KlientImap:
    """IMAP w trybie readonly z BODY.PEEK: serwer nie pozwala na zmiany, a maile nie zmieniają się w przeczytane."""

    def __init__(self, cfg: Config):
        self.adres, self.haslo = cfg.env("GMAIL_ADRES"), cfg.haslo_poczty
        self.p: imaplib.IMAP4_SSL | None = None

    def __enter__(self) -> "KlientImap":
        try:
            self.p = imaplib.IMAP4_SSL("imap.gmail.com", timeout=40)
            self.p.login(self.adres, self.haslo)
        except imaplib.IMAP4.error as e:
            raise BladPoczty("Gmail odrzucił logowanie. Sprawdź GMAIL_ADRES i GMAIL_HASLO_APLIKACJI w .env") from e
        except OSError as e:
            raise BladPoczty("Brak połączenia z pocztą Gmail") from e
        skrzynka = "INBOX"
        for w in self.p.list()[1] or []:
            m = re.search(rb'\(([^)]*)\) "[^"]*" "?([^"]+)"?$', w if isinstance(w, bytes) else b"")
            if m and b"\\All" in m.group(1):
                skrzynka = m.group(2).decode()
        ok, _ = self.p.select(f'"{skrzynka}"', readonly=True)
        if ok != "OK":
            raise BladPoczty("Nie udało się otworzyć skrzynki")
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            if self.p:
                self.p.logout()
        except Exception:
            pass

    def naglowki(self, od: date) -> Iterator[Mail]:
        assert self.p
        _, d = self.p.uid("search", None, f"(SINCE {od.day:02d}-{_MIES[od.month - 1]}-{od.year})")  # type: ignore[arg-type]
        uidy = (d[0] or b"").split()
        for i in range(0, len(uidy), 200):
            _, odp = self.p.uid("fetch", b",".join(uidy[i:i + 200]), "(X-GM-MSGID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            for cz in odp or []:
                if not isinstance(cz, tuple):
                    continue
                m = re.search(rb"X-GM-MSGID (\d+).*?UID (\d+)|UID (\d+).*?X-GM-MSGID (\d+)", cz[0])
                if not m:
                    continue
                gm, uid = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
                szesn = f"{int(gm):x}"
                w = z_mime(cz[1], szesn, f"https://mail.google.com/mail/u/0/#all/{szesn}")
                w.tekst = "uid:" + uid.decode()
                yield w

    def tresc(self, n: Mail) -> Mail:
        assert self.p
        _, odp = self.p.uid("fetch", n.tekst.removeprefix("uid:"), "(BODY.PEEK[])")
        for cz in odp or []:
            if isinstance(cz, tuple):
                return z_mime(cz[1], n.id, n.url)
        raise BladPoczty("Mail zniknął ze skrzynki")


# --- Gmail API ---
class GmailAuth:
    """Logowanie OAuth dla aplikacji na komputer. Token zostaje w data/gmail_token.json."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.id, self.sekret = cfg.env("GMAIL_CLIENT_ID"), cfg.env("GMAIL_CLIENT_SECRET")
        self.plik = cfg.katalog / "data" / "gmail_token.json"

    @property
    def skonfigurowane(self) -> bool:
        return bool(self.id and self.sekret)

    @property
    def polaczone(self) -> bool:
        return self.skonfigurowane and self.plik.exists()

    def adres_logowania(self, powrot: str) -> tuple[str, dict[str, str]]:
        stan, tajne = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        wyzwanie = base64.urlsafe_b64encode(hashlib.sha256(tajne.encode()).digest()).rstrip(b"=").decode()
        q = {"client_id": self.id, "redirect_uri": powrot, "response_type": "code", "scope": ZAKRES, "access_type": "offline", "prompt": "consent",
             "state": stan, "code_challenge": wyzwanie, "code_challenge_method": "S256", "login_hint": self.cfg.env("GMAIL_ADRES")}
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(q), {"stan": stan, "tajne": tajne, "powrot": powrot}

    def odbierz(self, kod: str, sesja: dict[str, str]) -> None:
        r = httpx.post("https://oauth2.googleapis.com/token", timeout=30, data={
            "client_id": self.id, "client_secret": self.sekret, "code": kod, "code_verifier": sesja["tajne"],
            "grant_type": "authorization_code", "redirect_uri": sesja["powrot"]})
        if r.status_code != 200:
            raise BladPoczty("Google nie wydał dostępu do poczty, spróbuj połączyć jeszcze raz")
        self._zapisz(r.json())

    def _zapisz(self, d: dict[str, Any]) -> dict[str, Any]:
        stary = json.loads(self.plik.read_text()) if self.plik.exists() else {}
        d = {"refresh_token": d.get("refresh_token") or stary.get("refresh_token"), "access_token": d["access_token"],
             "wygasa": time.time() + int(d.get("expires_in", 3600)) - 60}
        self.plik.write_text(json.dumps(d))
        try:
            self.plik.chmod(0o600)
        except OSError:
            pass
        return d

    def token(self) -> str:
        d = json.loads(self.plik.read_text())
        if d["wygasa"] < time.time():
            r = httpx.post("https://oauth2.googleapis.com/token", timeout=30, data={
                "client_id": self.id, "client_secret": self.sekret, "refresh_token": d["refresh_token"], "grant_type": "refresh_token"})
            if r.status_code != 200:
                self.plik.unlink(missing_ok=True)
                raise BladPoczty("Dostęp do Gmaila wygasł. Połącz pocztę ponownie w Ustawieniach")
            d = self._zapisz(r.json())
        return d["access_token"]


class KlientGmailApi:
    def __init__(self, cfg: Config):
        self.auth = GmailAuth(cfg)
        self.h = httpx.Client(timeout=40, base_url="https://gmail.googleapis.com/gmail/v1/users/me")

    def __enter__(self) -> "KlientGmailApi":
        return self

    def __exit__(self, *_: Any) -> None:
        self.h.close()

    def _get(self, sciezka: str, **q: Any) -> dict[str, Any]:
        for proba in range(3):
            r = self.h.get(sciezka, params=q, headers={"Authorization": f"Bearer {self.auth.token()}"})
            if r.status_code in (429, 500, 503):
                time.sleep(2 * (proba + 1))
                continue
            if r.status_code != 200:
                raise BladPoczty(f"Gmail API: HTTP {r.status_code}")
            return r.json()
        raise BladPoczty("Gmail API nie odpowiada")

    def naglowki(self, od: date) -> Iterator[Mail]:
        strona = ""
        while True:
            q: dict[str, Any] = {"q": f"after:{od:%Y/%m/%d}", "maxResults": 500}
            if strona:
                q["pageToken"] = strona
            d = self._get("/messages", **q)
            for m in d.get("messages") or []:
                w = self._get(f"/messages/{m['id']}", format="metadata", metadataHeaders=["From", "Subject", "Date"])
                nag = {h["name"].lower(): h["value"] for h in w["payload"].get("headers", [])}
                nazwa, adres = parseaddr(nag.get("from", ""))
                czas = datetime.fromtimestamp(int(w["internalDate"]) / 1000, timezone.utc)
                yield Mail(m["id"], _lokalnie(czas), adres.lower(), nazwa, nag.get("subject", ""), "", "", f"https://mail.google.com/mail/u/0/#all/{m['id']}")
            strona = d.get("nextPageToken") or ""
            if not strona:
                return

    def tresc(self, n: Mail) -> Mail:
        d = self._get(f"/messages/{n.id}", format="raw")
        w = z_mime(base64.urlsafe_b64decode(d["raw"] + "=="), n.id, n.url)
        w.czas = n.czas
        return w


def klient(cfg: Config) -> KlientImap | KlientGmailApi | None:
    """Gmail API, jeśli jest połączone; inaczej IMAP z hasłem aplikacji; inaczej nic."""
    if GmailAuth(cfg).polaczone:
        return KlientGmailApi(cfg)
    if cfg.smtp_gotowy:
        return KlientImap(cfg)
    return None


def od_kiedy(cfg: Config, ostatnio: str) -> date:
    if ostatnio:
        return (datetime.fromisoformat(ostatnio) - timedelta(days=2)).date()
    d = cfg.get("poczta.od", "2026-10-01")
    return d if isinstance(d, date) else date.fromisoformat(str(d))
