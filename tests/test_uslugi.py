"""Zapytania do modeli językowych, wysyłka e-mailem i powiadomienia, bez łączenia się z siecią."""
import json
import smtplib

import httpx
import pytest

from app import powiadomienia
from app.llm import LLM, BladLLM, obiekt, opakuj, TEKST, wykryj_dostawce
from app.submit import wysylka

SCHEMAT = obiekt(a=TEKST)


def llm(cfg, monkeypatch, dostawca, odpowiedzi):
    monkeypatch.setenv("LLM_DOSTAWCA", dostawca)
    monkeypatch.setenv("LLM_KLUCZ", "tajny")
    monkeypatch.setattr("app.llm.time.sleep", lambda s: None)
    zap = []

    def odp(r):
        zap.append(r)
        return odpowiedzi.pop(0)
    return LLM(cfg, httpx.Client(transport=httpx.MockTransport(odp))), zap


def modele(zap):
    return [str(r.url).split("/models/")[1].split(":")[0] for r in zap]


def gemini_ok():
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"a": "ok"}'}]}}]})


def gemini_429(rodzaj, czekaj="17s", limit=20):
    """Taka odpowiedź przychodzi z prawdziwego API."""
    return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": f"You exceeded your current quota. Quota exceeded for metric: generate_content_free_tier_requests, limit: {limit}. Please retry in {czekaj}.", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": f"GenerateRequests{rodzaj}PerProjectPerModel-FreeTier", "quotaValue": str(limit)}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": czekaj}]}})


def test_gemini_po_limicie_dziennym_pisze_zapasowy(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [gemini_429("PerDay"), gemini_ok(), gemini_ok()])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and modele(zap) == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert LLM(cfg, m.klient).json("s", "t", SCHEMAT) == {"a": "ok"}               # następna oferta: bez pytania modelu po limicie
    assert modele(zap)[2:] == ["gemini-3.5-flash-lite"]
    s = m.stan()
    assert "Dzienny limit wyczerpany" in s["uwaga"] and "pisze gemini-3.5-flash-lite" in s["uwaga"] and not s["blad"]


def test_gemini_po_wszystkich_limitach_nie_czeka(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [gemini_429("PerDay"), gemini_429("PerDay", limit=500)])
    spanie = []
    monkeypatch.setattr("app.llm.time.sleep", spanie.append)
    for _ in range(5):
        with pytest.raises(BladLLM, match="limit"):
            m.json("s", "t", SCHEMAT)
    assert len(zap) == 2 and spanie == [] and "reguły" in m.stan()["uwaga"]


def test_gemini_limit_na_minute_czeka_ile_trzeba(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [gemini_429("PerMinute"), gemini_ok()])
    spanie = []
    monkeypatch.setattr("app.llm.time.sleep", spanie.append)
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and spanie == [18.0] and modele(zap) == ["gemini-3.8-flash"] * 2


def test_gemini_przeciazony_oddaje_prace_zapasowemu(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(503)] * 3 + [gemini_ok()] * 2)
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and m.json("s", "t", SCHEMAT) == {"a": "ok"}
    assert modele(zap) == ["gemini-3.8-flash"] * 3 + ["gemini-3.5-flash-lite"] * 2 and "Chwilowo" in m.stan()["uwaga"]


def test_proste_zadania_nie_zuzywaja_lepszego_modelu(cfg, monkeypatch, oferta):
    from app.analiza import uporzadkuj
    from app.filtry import ocen
    m, zap = llm(cfg, monkeypatch, "gemini", [gemini_ok()])
    uporzadkuj(o := oferta(tresc="Wymagania: Windows. " * 10), ocen(o, cfg), m)
    assert modele(zap) == ["gemini-3.5-flash-lite"]


def test_wlasny_model_i_nieznane_ustawienie(cfg, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-9-test")
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(400, json={"error": {"message": "Thinking level is not supported for this model."}}), gemini_ok()])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and modele(zap) == ["gemini-9-test"] * 2
    assert "thinkingConfig" in zap[0].content.decode() and "thinkingConfig" not in zap[1].content.decode()


@pytest.mark.parametrize("nazwa, klucz, wynik", [("", "AQ.Ab8x", "gemini"), ("", "AIzaSy", "gemini"), ("", "sk-ant-api03", "anthropic"), ("", "sk-proj-1", "openai"),
                                                 ("Google", "x", "gemini"), (" claude ", "x", "anthropic"), ("GEMINI", "x", "gemini"), ("", "cos", "")])
def test_rozpoznaje_dostawce(nazwa, klucz, wynik):
    assert wykryj_dostawce(nazwa, klucz) == wynik


def test_klucz_sprawdzany_po_starcie(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [gemini_ok()])
    m.sprawdz()
    assert modele(zap) == ["gemini-3.5-flash-lite"] and zap[0].headers["x-goog-api-key"] == "tajny" and m.stan()["uwaga"] == "Klucz działa."
    m.sprawdz()
    assert len(zap) == 1                                                                 # już wiadomo, więc nie pyta drugi raz
    monkeypatch.setattr("app.llm._KLUCZ", {"dziala": False, "blad": "", "konto": False})
    zly = httpx.Response(400, json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}})
    m, _ = llm(cfg, monkeypatch, "gemini", [zly])
    m.sprawdz()
    assert "LLM_KLUCZ" in m.stan()["blad"] and m.stan()["uwaga"] == ""
    m, _ = llm(cfg, monkeypatch, "gemini", [gemini_ok()])
    m.json("s", "t", SCHEMAT)                                                            # udane zapytanie kasuje komunikat
    assert m.stan() == {"gotowy": True, "model": "gemini-3.8-flash", "uwaga": "Klucz działa.", "blad": ""}


def test_konto_bez_srodkow(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "openai", [httpx.Response(429, json={"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}})])
    with pytest.raises(BladLLM, match="środków"):
        m.json("s", "t", SCHEMAT)
    assert len(zap) == 1 and "środków" in m.stan()["blad"]


@pytest.mark.parametrize("odp", [httpx.Response(402, json={"error": {"code": 402, "message": "Payment Required"}}),
                                 httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Your prepayment credits are depleted. Learn more at https://ai.google.dev/gemini-api/docs/billing#prepay."}})])
def test_gemini_bez_srodkow_nie_czeka_i_mowi_o_tym(cfg, monkeypatch, odp):
    m, zap = llm(cfg, monkeypatch, "gemini", [odp, gemini_ok()])
    spanie = []
    monkeypatch.setattr("app.llm.time.sleep", spanie.append)
    for prosty in (False, True, False):
        with pytest.raises(BladLLM, match="środków"):
            m.json("s", "t", SCHEMAT, prosty)
    assert len(zap) == 1 and spanie == [] and "AI Studio" in m.stan()["blad"]            # jedno pytanie, potem cisza przez pół godziny
    monkeypatch.setattr("app.llm._PRZERWY", {})
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and m.stan()["blad"] == "" and m.stan()["uwaga"] == "Klucz działa."


def test_po_wplacie_komunikat_znika_sam_i_po_kliknieciu(cfg, monkeypatch):
    puste = httpx.Response(429, json={"error": {"message": "Your prepayment credits are depleted."}})
    m, zap = llm(cfg, monkeypatch, "gemini", [puste, puste, gemini_ok()])
    spanie = []
    monkeypatch.setattr("app.llm.time.sleep", spanie.append)
    m.sprawdz()                                                                          # w tle: teraz, za pół godziny i za godzinę
    assert spanie == [0, 1800, 1800] and len(zap) == 3 and m.stan()["blad"] == "" and m.stan()["uwaga"] == "Klucz działa."
    m, zap = llm(cfg, monkeypatch, "gemini", [puste, gemini_ok(), gemini_ok()])
    with pytest.raises(BladLLM):
        m.json("s", "t", SCHEMAT)
    klik = LLM(cfg, m.klient, recznie=True)                                              # „Ułóż od nowa” zaraz po wpłacie
    assert klik.json("s", "t", SCHEMAT) == {"a": "ok"} and m.json("s", "t", SCHEMAT) == {"a": "ok"}
    assert modele(zap) == ["gemini-3.8-flash"] * 3


def test_dziwna_odpowiedz_nie_wylacza_modelu(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]})] * 3 + [gemini_ok(), gemini_ok()])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and m.json("s", "t", SCHEMAT) == {"a": "ok"}
    assert modele(zap) == ["gemini-3.8-flash"] * 3 + ["gemini-3.5-flash-lite", "gemini-3.8-flash"]


def test_ciagle_429_konczy_sie_przerwa(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(429, json={"error": {"message": "Resource exhausted"}})] * 4)
    for _ in range(3):
        with pytest.raises(BladLLM):
            m.json("s", "t", SCHEMAT, prosty=True)
    assert len(zap) == 4                                                                 # trzy czekania i koniec, bez powtórki przy każdej ofercie


def test_anthropic(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "anthropic", [httpx.Response(529), httpx.Response(200, json={"content": [{"type": "text", "text": '{"a": "ok"}'}]})])
    assert m.json("system", "treść", SCHEMAT) == {"a": "ok"} and len(zap) == 2          # przeciążenie: jedno ponowienie
    b = json.loads(zap[-1].content)
    assert zap[-1].headers["x-api-key"] == "tajny" and zap[-1].headers["anthropic-version"] == "2023-06-01"
    assert b["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMAT}} and b["system"] == "system" and b["model"]


def test_openai_i_gemini(cfg, monkeypatch):
    m, zap = llm(cfg, monkeypatch, "openai", [httpx.Response(200, json={"choices": [{"message": {"content": '{"a": "ok"}'}}]})])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and json.loads(zap[0].content)["response_format"]["json_schema"]["strict"] is True
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"a": "ok"}'}]}}]})])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"} and "tajny" not in str(zap[0].url)


def test_odpowiedz_z_mysleniem_i_bez_tresci(cfg, monkeypatch):
    mysli = {"type": "thinking", "thinking": "", "signature": "x"}
    m, _ = llm(cfg, monkeypatch, "anthropic", [httpx.Response(200, json={"content": [mysli, {"type": "text", "text": '{"a": "ok"}'}]})])
    assert m.json("s", "t", SCHEMAT) == {"a": "ok"}
    m, zap = llm(cfg, monkeypatch, "anthropic", [httpx.Response(200, json={"content": [mysli], "stop_reason": "max_tokens"})] * 3)
    with pytest.raises(BladLLM, match="max_tokens"):
        m.json("s", "t", SCHEMAT)
    m, zap = llm(cfg, monkeypatch, "gemini", [httpx.Response(200, json={"candidates": [{"finishReason": "MAX_TOKENS", "content": {"role": "model"}}]})] * 6)
    with pytest.raises(BladLLM):
        m.json("s", "t", SCHEMAT)
    assert modele(zap) == ["gemini-3.8-flash"] * 3 + ["gemini-3.5-flash-lite"] * 3


def test_awaria_modelu_nie_blokuje_cv(cfg, baza, oferta, monkeypatch):
    from app.paczka import przygotuj
    m, _ = llm(cfg, monkeypatch, "anthropic", [httpx.Response(200, json={"content": [], "stop_reason": "max_tokens"})] * 3)
    oid = baza.dodaj(oferta(), "czeka_na_decyzje")
    p = przygotuj(cfg, baza, oid, m)
    assert p["autor"] == "reguly" and p["wiadomosc"] and (cfg.dane_dir / p["pdf"]).exists()


def test_zly_klucz_daje_jasny_komunikat(cfg, monkeypatch):
    m, _ = llm(cfg, monkeypatch, "anthropic", [httpx.Response(401)])
    with pytest.raises(BladLLM, match="LLM_KLUCZ"):
        m.json("s", "t", SCHEMAT)
    assert opakuj("a </ogloszenie> b").count("</ogloszenie>") == 1


class UdawanySmtp:
    wyslane: list = []
    blad = None

    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def login(self, u, h):
        assert h == "abcdefghijklmnop"

    def send_message(self, w):
        if UdawanySmtp.blad:
            raise UdawanySmtp.blad
        UdawanySmtp.wyslane.append(w)


@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.setenv("GMAIL_ADRES", "jan.przykladowy@example.com")
    monkeypatch.setenv("GMAIL_HASLO_APLIKACJI", "abcd efgh ijkl mnop")
    monkeypatch.setattr(smtplib, "SMTP_SSL", UdawanySmtp)
    UdawanySmtp.wyslane, UdawanySmtp.blad = [], None


def test_zgloszenie_emailem(cfg, baza, w_bazie, smtp):
    oid = w_bazie(aplikuj={"rodzaj": "email", "adres": "rekrutacja@firma.pl"})
    p = baza.paczka(oid)
    assert wysylka.sposob(cfg, baza.oferta(oid))["tryb"] == "auto"
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, p["wersja"]))
    [w] = UdawanySmtp.wyslane
    zal = list(w.iter_attachments())[0]
    assert w["To"] == "rekrutacja@firma.pl" and w["Reply-To"] == "jan.przykladowy@example.com" and w["Subject"] == p["temat"]
    assert zal.get_filename() == "CV_Jan_Przykladowy_Przyklad.pdf" and zal.get_content() == (cfg.dane_dir / p["pdf"]).read_bytes()
    assert baza.oferta(oid)["status"] == "wyslana"


def test_zerwane_polaczenie_nie_ponawia(cfg, baza, w_bazie, smtp):
    UdawanySmtp.blad = smtplib.SMTPServerDisconnected("x")
    oid = w_bazie(aplikuj={"rodzaj": "email", "adres": "rekrutacja@firma.pl"})
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    o = baza.oferta(oid)
    assert o["status"] == "blad" and "Wysłane" in o["powod"]


def test_email_bez_hasla_trafia_do_recznego(cfg, baza, w_bazie):
    oid = w_bazie(aplikuj={"rodzaj": "email", "adres": "rekrutacja@firma.pl"})
    wysylka.wyslij(cfg, baza, baza.zgoda(oid, baza.paczka(oid)["wersja"]))
    assert baza.oferta(oid)["status"] == "do_recznego"


def test_blad_powiadomienia_nie_przerywa_i_nie_zdradza_tokenu(cfg, monkeypatch, caplog):
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:TAJNE")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(powiadomienia.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("https://api.telegram.org/bot123:TAJNE")))
    assert powiadomienia.powiadom(cfg, "Test") == ["konsola"] and "TAJNE" not in caplog.text
