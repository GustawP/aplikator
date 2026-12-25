"""Model nie może dopisać niczego, czego nie ma w Master CV. Przykłady pochodzą z prawdziwych odpowiedzi Gemini."""
import json

import pytest

from app import cv, pipeline
from app import wiadomosc as wmod
from app.config import KATALOG
from app.kontrola import Kontrola
from app.mastercv import MasterCV, t
from app.paczka import edytuj, oczysc, przygotuj


@pytest.fixture(scope="module")
def m():
    return MasterCV(KATALOG / "master_cv.example.yaml")


@pytest.fixture(scope="module")
def k(m):
    return Kontrola(m)


@pytest.mark.parametrize("src, tekst, slowo", [
    ("chatbot.testy", "Zapewnienie jakości i automatyzacja wdrożeń: 42 testy w GitHub Actions, których integracja pozwoliła wykryć i wyeliminować 6 krytycznych błędów", "krytycznych"),
    ("biuro.staz", "Podczas stażu: analiza, porządkowanie i archiwizacja dokumentów, praca w programach Comarch, ALA i MS Excel", "archiwizacja"),
    ("komisja.wnioski", "Skrupulatna weryfikacja wniosków, przygotowywanie decyzji w oparciu o regulacje oraz obsługa bieżących zapytań interesantów", "interesantow"),
    ("chatbot.testy", "Monitorowanie poprawności działania systemu i automatyczne testy integracyjne", "monitorowanie"),
    ("komisja.kieruje", "Kierowanie pracami komisji odpowiedzialnej za rzetelne i poufne rozpatrywanie wniosków o stypendia i zapomogi", "poufne"),
    ("biuro.it", "Od kilku lat pomoc w sprawach informatycznych biura, automatyzacja raportów w Pythonie", "raportow"),
    ("komisja.wnioski", "Weryfikacja wniosków i przygotowywanie decyzji w MS Excel", "excel"),            # narzędzie z innej pracy
    ("biuro.jpk", "Wdrożenie narzędzia na Windows wraz z dokumentacją techniczną", "dokumentacja techniczna"),
])
def test_zmyslenia_w_punktach(k, src, tekst, slowo):
    zle = k.punkt(src, tekst)
    assert any(slowo[:8] in x for x in zle), zle


@pytest.mark.parametrize("tekst", [
    "Posiadam certyfikat języka angielskiego na poziomie C2.",
    "Student informatyki z biegłą obsługą systemów Windows i Linux.",
    "Mam praktyczne doświadczenie w automatyzacji procesów biznesowych i integracji danych z wykorzystaniem Pythona i SQL, m.in. przy wdrażaniu narzędzi księgowych.",
    "Praca w komisji stypendialnej nauczyła mnie skrupulatnej analizy incydentów.",
    "Proven track record of team leadership.",
    "Tworzę narzędzia automatyzujące obieg danych finansowych.",
    "Experienced in leading a committee, detail-oriented administrative work, and automating data processing using Python and SQL.",
    "Experienced in agreeing client requirements, verifying software fixes, and deploying tools in an accounting environment.",
    "Przygotowuję decyzje zgodnie z przepisami prawnymi i regulaminami.",
    "Zajmowałem się automatyzacją powtarzalnych zadań w biurze.",
    "My background with Jira workflows allows me to resolve support cases efficiently.",
    "I am available immediately for full-time work, including shift models.",
    "Od kilku lat zapewniam wsparcie w środowisku Windows, dbając o stabilność i bezbłędne działanie systemów biurowych.",
    "I have 5 years of experience in Python.",
    "Mam 3 lata doświadczenia w testowaniu oprogramowania.",
    "I significantly improved the performance of the accounting system.",
    "Zarządzałem budżetem wydarzeń studenckich.",
    "I managed a team of 12 developers.",
    "W projekcie wykryłem i usunąłem 6 krytycznych błędów.",
    "Odpowiadałem za obsługę klientów biura rachunkowego.",
    "I deployed the chatbot to production on AWS.",
    "Prowadziłem szkolenia dla pracowników biura.",
    "I trained deep learning models for image recognition.",
    "Tworzyłem raporty i zestawienia w MS Excel dla zarządu.",
    "Zajmowałem się archiwizacją dokumentów w komisji stypendialnej.",
    "W biurze rachunkowym zbudowałem chatbota w Pythonie.",
    "As chair of the committee I built a REST API in C#.",
    "Ukończyłem studia magisterskie z informatyki.",
    "I speak fluent German and English.",
    "Administruję siecią i serwerami w biurze rachunkowym.",
    "Organizowałem szkolenia i konferencje dla pracowników biura.",
    "Odpowiadałem za logistykę magazynu i transport towarów.",
    "Instalowałem serwery i sieci w biurze rachunkowym.",
    "Przeprowadziłem audyt bezpieczeństwa systemów.",
])
def test_zmyslenia_w_podsumowaniu(k, tekst):
    assert k.tekst(tekst)


@pytest.mark.parametrize("tytul, firma, tekst", [
    ("Game Playtester", "Alfa Games", "Dear Hiring Team,\n\nI am applying for the Game Playtester position at Alfa Games. I am a Computer Science student at Example University in Warsaw. In a team chatbot project we run 42 automated tests in GitHub Actions, and integrating the components revealed 6 bugs that earlier tests had missed. I also test how KSeF e-invoices are issued and sent in an online shop. I am available immediately and can work up to full time."),
    ("Business Analyst Intern", "Beta Consulting", "Dear Hiring Team,\n\nI am writing to apply for the Business Analyst Intern position. I study Computer Science with a specialisation in Data Science at Example University. As chair of the University Scholarship Committee, I review applications and prepare decisions in line with the regulations. In a student research group, I led the team that built a chatbot with OpenAI and LangChain. I am available from now on, up to full-time."),
    ("Deep Learning Intern", "Gamma Chips", "Dear Hiring Team,\n\nI am applying for the Deep Learning Intern position. At university I train machine learning models in scikit-learn, including decision trees, KNN and logistic regression, and use cross-validation to tune them. I also track Q-learning experiments in MLflow. Beyond that, I wrote a command-line tool in C++ that hides encrypted messages in PNG and BMP images."),
    ("Staż w dziale IT", "Firma", "Dzień dobry,\n\nchciałbym aplikować na staż w dziale IT. Od kilku lat pomagam biuru rachunkowemu w bieżących sprawach informatycznych. Wdrożyłem tam narzędzie na Windows, które poprawia pliki JPK_FA, przygotowałem do niego instrukcję i pomagam użytkowniczce. Na co dzień używam też Linuksa. Mogę zacząć od zaraz, także na pełny etat."),
    ("Młodszy Tester", "Firma", "Dzień dobry,\n\nzgłaszam się na stanowisko Młodszego Testera. W projekcie zespołowym mamy 42 testy, które uruchamiają się automatycznie w GitHub Actions. Połączenie komponentów pokazało 6 błędów, których wcześniejsze testy nie wykryły. Sprawdzam też, czy sklep internetowy poprawnie wystawia i wysyła e-faktury KSeF."),
    ("Stażystka / Stażysta w Dziale Finansów", "Delta Motors", "Dzień dobry,\n\naplikuję na stanowisko Stażysty w Dziale Finansów. Podczas stażu w biurze rachunkowym zdobyłem praktyczne doświadczenie w pracy z dokumentami finansowymi oraz w programie MS Excel. Jako przewodniczący Uczelnianej Komisji Stypendialnej weryfikuję wnioski i przygotowuję decyzje w oparciu o regulaminy i procedury. Jestem dostępny od zaraz w wymiarze do pełnego etatu."),
    # wiadomości, które wcześniejsza wersja kontroli niesłusznie zatrzymywała
    ("Stażysta/ka ds. Employer Brandingu", "Epsilon Med", "Dzień dobry,\n\naplikuję na stanowisko: Stażysta/ka ds. Employer Brandingu.\n\nJako organizator i kadra wyjazdu studenckiego zorganizowałem transport dla 60 uczestników, wyżywienie oraz atrakcje.\n\nW biurze rachunkowym pracowałem z dokumentami i programem MS Excel.\n\nJestem dostępny od zaraz, do pełnego etatu."),
    ("Specjalista ds. wsparcia technicznego klientów", "Zeta Serwis", "Dzień dobry,\n\naplikuję na stanowisko Specjalisty ds. wsparcia technicznego klientów w Zeta Serwis. Od kilku lat odpowiadam za wsparcie techniczne w sprawach IT w biurze rachunkowym, gdzie wdrożyłem oprogramowanie na Windows wraz z instrukcją i bezpośrednią pomocą dla użytkowniczki. Ponadto w ramach wdrożenia KSeF ustalam na bieżąco wymagania z księgową, przeprowadzam testy działania systemu i instaluję aktualizacje na serwerze. Jestem dostępny od zaraz do pracy w pełnym wymiarze etatu."),
])
def test_prawdziwe_wiadomosci_przechodza_w_calosci(m, k, oferta, tytul, firma, tekst):
    assert cv.sprawdz_tekst("wiadomosc", tekst, "", m, oferta(tytul=tytul, firma=firma), k) == (tekst, [])


def test_wypada_tylko_zmyslone_zdanie(m, k, oferta):
    o = oferta(tytul="Staż w dziale IT", firma="Firma")
    dobre = ["Dzień dobry,\n\naplikuję na staż w dziale IT.", "Od kilku lat pomagam w bieżących sprawach informatycznych biura rachunkowego.", "W kole naukowym kierowałem zespołem, który zbudował chatbota na OpenAI i LangChain."]
    t, zle = cv.sprawdz_tekst("wiadomosc", " ".join([dobre[0], dobre[1], "Usprawniłem procesy biznesowe w firmie.", dobre[2]]), "", m, o, k)
    assert t == " ".join(dobre) and "biznesowe" in zle
    assert wmod.z_dostepnoscia(t, "pl").endswith("\n\nMogę zacząć od zaraz i pracować do pełnego etatu.") and wmod.z_dostepnoscia("Jestem dostępny.", "pl") == "Jestem dostępny."
    assert cv.sprawdz_tekst("wiadomosc", "Dzień dobry,\n\naplikuję na staż w dziale IT. Usprawniłem procesy biznesowe. Zarządzałem budżetem.", "", m, o, k)[0] == ""


def test_prawda_przechodzi(k, m):
    for j in ("pl", "en"):
        assert [s for s in m.po_id if s != "podsumowanie" and k.punkt(s, m.tekst(s, j))] == []
        assert [n for g in ("atuty", "atuty_drugie") for n, a in m.d[g].items() if k.tekst(t(a, j))] == [] == k.tekst(m.tekst("podsumowanie", j))
    assert m.zna("JPK") and m.zna(".NET") and not m.zna("SAP") and not m.zna("Kubernetes")
    for src, tekst in (("biuro.it", "Bieżące wsparcie IT dla użytkowników biura rachunkowego oraz rozwiązywanie problemów technicznych"),
                       ("ksef.opis", "Agreeing requirements with the accountant, testing e-invoicing solutions, and deploying updates to the server environment"),
                       ("chatbot.testy", "Automatyzacja 42 testów w GitHub Actions; integracja komponentów ujawniła 6 błędów, których wcześniejsze testy nie wyłapały"),
                       ("studia.aplikacja", "Projekt zespołowy aplikacja mobilna: realizacja wywiadów z użytkownikami, prototypowanie w Figmie oraz planowanie zadań w Jirze")):
        assert k.punkt(src, tekst) == []
    assert k.tekst("Student informatyki (Data Science) na Akademii Przykładowej ze znajomością języka angielskiego na poziomie C2. Znam biegle język angielski (C2) oraz niemiecki (B1).") == []


def test_wiadomosc_z_regul_nie_powtarza_sie(m, oferta):
    for j in ("pl", "en"):
        for kat in m.d["atuty"]:
            a = wmod.napisz(oferta(), m, j, kat).split("\n\n")[2].lower()
            assert all(a.count(x) <= 1 for x in ("chatbot", "scikit-learn", "github actions", "rest api w c#", "langchain", "biurze rachunkowym", "accounting office")), (kat, j, a)


def test_podpis_dodaje_program(m):
    assert wmod.bez_podpisu("Dzień dobry,\r\n\r\ntreść.\n\n\nZ poważaniem,\nJan Przykładowy\n+48 000 000 000\n", m) == "Dzień dobry,\n\ntreść."
    assert wmod.podpis(m, "pl") == "Pozdrawiam\nJan Przykładowy\n+48 000 000 000"


class Model:
    gotowy, dostawca = True, "gemini"

    def __init__(self, *odp):
        self.odp, self.pytania = list(odp), []

    def json(self, system, tresc, schemat, prosty=False):
        self.pytania.append(tresc)
        return self.odp.pop(0)

    def stoi(self):
        return ""


DOBRA = "Dzień dobry,\n\naplikuję na staż w dziale IT. Od kilku lat pomagam w bieżących sprawach informatycznych biura rachunkowego i wdrożyłem tam narzędzie na Windows. Studiuję informatykę na Akademii Przykładowej. Jestem dostępny od zaraz, do pełnego etatu."


def odp(wiadomosc=DOBRA, podsumowanie="", **punkty):
    return {"podsumowanie": podsumowanie, "temat": "Aplikacja na staż", "wiadomosc": wiadomosc, "punkty": [{"id": s.replace("_", "."), "tekst": x} for s, x in punkty.items()]}


def test_model_dostaje_jedna_szanse_na_poprawke(m, oferta):
    o = oferta(kategoria="helpdesk")
    zla = "Dzień dobry,\n\naplikuję na staż w dziale IT. Usprawniłem procesy biznesowe biura rachunkowego i wdrożyłem tam krytyczne systemy. Jestem dostępny od zaraz, do pełnego etatu, a pracę mogę zacząć nawet w tym tygodniu, jeśli będzie taka potrzeba."
    model = Model(odp(zla, biuro_it="Bieżące wsparcie IT użytkowników biura rachunkowego"), odp())
    doc, wiad, cofniete = cv.zredaguj(cv.uloz(o, m, "pl"), o, m, model)
    assert len(model.pytania) == 2 and "ODRZUCIŁ" in model.pytania[1] and "biznesowe" in model.pytania[1]
    assert wiad["wiadomosc"] == DOBRA + "\n\nPozdrawiam\nJan Przykładowy\n+48 000 000 000" and "biznesowe" in cofniete and "wiadomosc" in doc["wypadlo"]
    assert next(x["tekst"] for x in cv.teksty(doc) if x["src"] == "biuro.it") == "Bieżące wsparcie IT użytkowników biura rachunkowego"
    model = Model(odp(zla), odp(zla))
    _, wiad, cofniete = cv.zredaguj(cv.uloz(o, m, "pl"), o, m, model)
    assert wiad == {} and "biznesowe" in cofniete                                       # zostaje wiadomość z reguł
    model = Model(odp())
    cv.zredaguj(cv.uloz(o, m, "pl"), o, m, model)
    assert len(model.pytania) == 1                                                      # dobra odpowiedź nie kosztuje drugi raz


def test_czyszczenie_gotowych_cv(cfg, baza, oferta, monkeypatch):
    ids = [baza.dodaj(oferta(url=f"https://www.pracuj.pl/praca/x,oferta,{n}", portal_id=str(n), firma=f"Firma {n}"), "czeka_na_decyzje") for n in (1, 2, 3)]
    # tak wyglądały paczki z poprzedniej wersji: bez kontroli treści
    monkeypatch.setattr(cv, "sprawdz_tekst", lambda src, tekst, *a: (tekst, []))
    model = Model(*[odp(DOBRA + " Zajmowałem się archiwizacją dokumentów.", biuro_it="Bieżące wsparcie IT użytkowników biura rachunkowego", biuro_jpk="Wdrożenie narzędzia, które wyeliminowało krytyczne błędy") for _ in ids])
    for i in ids:
        assert przygotuj(cfg, baza, i, model)["autor"] == "llm"
    monkeypatch.undo()
    edytuj(cfg, baza, ids[2], {"temat": "Mój temat"})
    moja = baza.paczka(ids[2])["wersja"]
    assert "archiwizacją" in baza.paczka(ids[0])["wiadomosc"] and "krytyczne" in json.dumps(baza.paczka(ids[0])["cv"], ensure_ascii=False)
    assert pipeline.oczysc_cv(cfg, baza) == 2 and pipeline.oczysc_cv(cfg, baza) == 0 and pipeline.POSTEP["trwa"] is False
    p = baza.paczka(ids[0])
    tresc = json.dumps(p["cv"], ensure_ascii=False)
    assert "archiwizacją" not in p["wiadomosc"] and "krytyczne" not in tresc and "Bieżące wsparcie IT użytkowników" in tresc and p["autor"] == "llm"
    assert baza.paczka(ids[2])["wersja"] == moja and not oczysc(cfg, baza, ids[2])       # Twoje poprawki zostają
    assert not baza.wiele("SELECT * FROM zgody") and baza.liczniki()["czeka_na_decyzje"] == 3
