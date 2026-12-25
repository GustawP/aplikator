import pytest

from app.db import teraz
from app.mail import monitor
from app.mail.klasyfikacja import Mail, rozpoznaj

PRACUJ = "noreply@aplikacje.pracuj.pl"


def mail(temat, tekst, nadawca=PRACUJ, nazwa="", ident="m1", czas="2026-11-05T10:00:00", html=""):
    return Mail(ident, czas, nadawca, nazwa, temat, tekst, html, f"https://mail.google.com/mail/u/0/#all/{ident}")


STOPKA = ("\n[Przejdź do moich aplikacji](https://www.pracuj.pl/konto/moje-aplikacje?aid=448&oid=1001)\n[Inna oferta](https://www.pracuj.pl/praca/inna,oferta,9999)")


@pytest.mark.parametrize("temat,tekst,status", [
    ("IT Support: Twoja aplikacja jest już u pracodawcy.", "Dzień dobry, proces rekrutacji właśnie się rozpoczął, a Twoja aplikacja jest już u pracodawcy.", "dostarczona"),
    ("IT Support: pracodawca zapoznał się z Twoją aplikacją.", "Dzień dobry, pracodawca Przykład Sp. z o.o. zapoznał się z Twoją aplikacją na stanowisko IT Support.", "obejrzana"),
    ("IT Support: pracodawca zakończył rekrutację.", "pracodawca Przykład Sp. z o.o. zakończył zbieranie aplikacji na stanowisko IT Support. Skontaktuje się z kandydatami, którzy spełniają wymogi oferty.", "nabor_zamkniety"),
    ("IT Support: pracodawca zakończył rekrutację.", "pracodawca Przykład Sp. z o.o. zakończył rekrutację na stanowisko IT Support. Jeśli pracodawca nie skontaktował się z Tobą, oznacza to, że tym razem zdecydował się na współpracę z kimś innym.", "odmowa"),
    ("IT Support: pracodawca nie zdecydował się na współpracę z Tobą.", "pracodawca Przykład Sp. z o.o. zmienił status Twojej aplikacji.", "odmowa"),
    ("IT Support: pracodawca czeka na dodatkowe informacje od Ciebie.", "Pracodawca czeka na Twoje odpowiedzi od 24 godzin", "wymaga_dzialania"),
])
def test_pracuj(temat, tekst, status):
    r = rozpoznaj(mail(temat, tekst + STOPKA))
    assert (r.klasa, r.status, r.portal_id, r.stanowisko) == ("status", status, "1001", "IT Support")


@pytest.mark.parametrize("nadawca,temat,tekst,status", [
    ("rekrutacja+1@mail.erecruiter.pl", "Firma S.A. - Informacja o Twojej aplikacji na stanowisko Staż IT", "Serdecznie dziękujemy za zainteresowanie. Tym razem Twoja kandydatura nie została zakwalifikowana do kolejnego etapu rekrutacji.", "odmowa"),
    ("rekrutacja+2@mail.erecruiter.pl", "Rekrutacja Alfa na stanowisko Service Desk.", "Dziękujemy za zainteresowanie pracą.\nNiestety tym razem nie możemy zaprosić Cię do współpracy.", "odmowa"),
    ("rekrutacja+3@mail.erecruiter.pl", "Beta - Information about your application for the position of Data Intern", "Although this time we’ve decided to move forward with other candidates, we appreciate your interest.", "odmowa"),
    ("mail@stage.erecruiter.pl", "Gamma - Dziękujemy za złożenie aplikacji na stanowisko Stażysta IT", "Bardzo dziękujemy za złożenie aplikacji. Jeśli Twoje doświadczenie nas zainteresuje, zaprosimy Cię na rozmowę kwalifikacyjną.", "dostarczona"),
    ("noreply@darwinbox.in", "Action Required - Technical and English Test", "Thank you for applying for the Video Game Tester role at Delta! Please complete the test within 3 days.", "wymaga_dzialania"),
    ("anna.nowak@firma.pl", "Rekrutacja Staż IT", "Dzień dobry, zapraszamy Cię na rozmowę we wtorek o 10:00. Prosimy o potwierdzenie.", "wymaga_dzialania"),
    ("hr@firma.pl", "Podziękowanie za zainteresowanie ofertą", "Proces rekrutacyjny, w ramach którego otrzymaliśmy Twoją aplikację, został już zakończony.", "nabor_zamkniety"),
])
def test_inne_systemy(nadawca, temat, tekst, status):
    r = rozpoznaj(mail(temat, tekst, nadawca))
    assert (r.klasa, r.status) == ("status", status)


@pytest.mark.parametrize("nadawca,temat,klasa", [
    (PRACUJ, "Podsumowanie Twoich aplikacji", "podsumowanie"), ("rekomendacje@wysylka.pracuj.pl", "Data Analyst - to ostatni moment", "alert"),
    ("notifications@smartrecruiters.com", "Your one-time-passcode", "konto"), ("sklep@allegro.pl", "Twoje zamówienie", "inne"),
])
def test_nie_zmieniaja_statusow(nadawca, temat, klasa):
    assert rozpoznaj(mail(temat, "Treść", nadawca)).klasa == klasa


def test_alert_daje_linki():
    r = rozpoznaj(mail("PKO Bank Polski - nowe oferty", "[Stażystka/Stażysta - systemy Microsoft](https://kariera.pkobp.pl/job/Warszawa-Staz/1465555733/?from=email)\n[Wypisz](https://kariera.pkobp.pl/unsubscribe)",
                       "0001234567-jobnotification@noreply12.jobs2web.com"))
    assert r.linki == [("https://kariera.pkobp.pl/job/Warszawa-Staz/1465555733/?from=email", "Stażystka/Stażysta - systemy Microsoft")]


def _wynik():
    return {"maile": 0, "zmiany": 0, "dodane": 0, "do_sprawdzenia": 0, "linki": 0}


def test_alert_z_pracuj_otwiera_wlasciwa_oferte(cfg, baza, oferta):
    """Pod samym numerem Pracuj.pl pokazuje ogólną listę ofert. Tak przepadały oferty z alertów, a odnośniki przy aplikacjach z poczty nie otwierały ogłoszenia."""
    from app import pipeline, porzadki
    P, w = "https://www.pracuj.pl/praca/", _wynik()
    monitor.przetworz(baza, mail("Staż IT - to ostatni moment", "[Staż IT](https://pracuj.pl/praca/staz-it-warszawa,oferta,1005200001?sendid=abc&utm_source=mail)", "rekomendacje@wysylka.pracuj.pl", ident="n", czas=teraz()), w)
    assert w["linki"] == 1 and [a[0] for a in pipeline._alerty(cfg, baza)] == [P + "staz-it-warszawa,oferta,1005200001"]
    monitor.przetworz(baza, mail("Analityk: Twoja aplikacja jest już u pracodawcy.", "Twoja aplikacja jest już u pracodawcy" + STOPKA.replace("oid=1001", "oid=1005200002"), ident="p", czas=teraz()), w)
    znana = baza.dodaj(oferta(url=P + "oferta,1005200003", portal_id="1005200003", tytul="Staż w kadrach", firma="Inna Firma"), "odfiltrowana")
    with baza.tx() as c:
        c.executemany("INSERT INTO alerty(url, tytul, firma, czas, wczytany) VALUES(?,'','',?,1)", [(P + f"oferta,{n}", teraz()) for n in (1005200003, 1005200004)])
    baza.ustaw("wersja_danych", "8")
    porzadki.przy_starcie(cfg, baza)
    assert sorted(a[0] for a in pipeline._alerty(cfg, baza)) == [P + "staz-it-warszawa,oferta,1005200001", P + "x,oferta,1005200004"]      # przepadły wraca, a znany nie
    assert baza.oferta(znana)["adres"] == P + "x,oferta,1005200003" and baza.oferta(znana)["url"] == P + "oferta,1005200003"
    assert not baza.wiele("SELECT 1 FROM oferty WHERE adres LIKE '%/praca/oferta,%'") and baza.wez("wersja_danych") == "9"


def test_status_wyslanej_aplikacji(baza, oferta):
    oid = baza.dodaj(oferta(), "wyslana", czas="2026-11-01T09:00:00")
    w = _wynik()
    monitor.przetworz(baza, mail("Staż: pracodawca zapoznał się z Twoją aplikacją.", "pracodawca X zapoznał się z Twoją aplikacją" + STOPKA, ident="a", czas="2026-11-05T10:00:00"), w)
    assert baza.oferta(oid)["status"] == "obejrzana" and baza.oferta(oid)["mail_url"].endswith("/a")
    monitor.przetworz(baza, mail("Staż: Twoja aplikacja jest już u pracodawcy.", "a Twoja aplikacja jest już u pracodawcy" + STOPKA, ident="b", czas="2026-11-06T10:00:00"), w)
    assert baza.oferta(oid)["status"] == "obejrzana"            # status się nie cofa
    monitor.przetworz(baza, mail("Staż: pracodawca zakończył rekrutację.", "tym razem zdecydował się na współpracę z kimś innym" + STOPKA, ident="c", czas="2026-11-09T10:00:00"), w)
    assert baza.oferta(oid)["status"] == "odmowa" and [h["na"] for h in baza.historia(oid)] == ["wyslana", "obejrzana", "odmowa"]


def test_mail_potwierdza_formularz_ktory_konczylem_sam(baza, oferta):
    """Potwierdzenie przychodzi sekundę po wysłaniu. Bez szukania go w poczcie formularz łatwo wysłać drugi raz."""
    oid, w = baza.dodaj(oferta(), "do_recznego"), _wynik()
    baza.status(oid, "do_recznego", "x", powod="Dokończ formularz w swojej przeglądarce")
    monitor.przetworz(baza, mail("Staż: Twoja aplikacja jest już u pracodawcy.", "a Twoja aplikacja jest już u pracodawcy" + STOPKA, ident="p"), w)
    assert (baza.oferta(oid)["status"], baza.oferta(oid)["powod"], w["dodane"]) == ("dostarczona", "", 0)
    # eRecruiter nie podaje numeru oferty: liczy się firma i stanowisko
    b = baza.dodaj(oferta(url="https://www.pracuj.pl/praca/x,oferta,2002", portal_id="2002", tytul="Praktykant w Dziale Kadr i Płac", firma="ZAKŁADY OMEGA SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"), "blad")
    monitor.przetworz(baza, mail("Zakłady Omega sp. z o.o. - Dziękujemy za złożenie aplikacji na stanowisko Praktykant w Dziale Kadr i Płac",
                                 "Witaj Jan Przykładowy,\nDziękujemy za złożenie aplikacji na stanowisko Praktykant w Dziale Kadr i Płac i czas poświęcony na wypełnienie kwestionariuszy.", "mail@stage.erecruiter.pl", ident="e"), w)
    assert baza.oferta(b)["status"] == "dostarczona" and w["dodane"] == 0


PROGRAM = "Data Platform Talent Development Program"


def test_przejscie_na_strone_firmy_to_jeszcze_nie_aplikacja(baza, oferta):
    """Pracuj.pl wysyła tego maila już po wejściu na stronę firmy. Aplikację potwierdza dopiero mail od niej, często podpisany skrótem nazwy."""
    oid, w = baza.dodaj(oferta(tytul=PROGRAM, firma="Kowalski & Gamma"), "do_recznego"), _wynik()
    monitor.przetworz(baza, mail(PROGRAM + ": pracodawca udziela bezpośrednich informacji.", "niestety nie możemy pokazać Ci statusu tej aplikacji. Pracodawca zdecydował się na bezpośrednie udzielanie szczegółowych informacji." + STOPKA, ident="a"), w)
    assert baza.oferta(oid)["status"] == "do_recznego" and w["dodane"] == w["do_sprawdzenia"] == 0
    monitor.przetworz(baza, mail("Kariera w K&G - Twoja aplikacja", f"Anna , Bardzo dziękujemy za Twoją aplikację {PROGRAM} ! W ciągu najbliższych dni otrzymasz od nas informacje dotyczące statusu", "workday@kg.example", ident="b"), w)
    assert baza.oferta(oid)["status"] == "dostarczona"
    t = monitor.przetworz(baza, mail("Kariera w K&G - Zaproszenie do Oceny Online", "Dziękujemy, że poświęciłeś/-aś czas na przesłanie swojej aplikacji! Z przyjemnością zapraszamy Cię do kolejnego kroku w procesie rekrutacyjnym: oceny online.",
                                          "workday@kg.example", ident="c"), w)
    assert baza.oferta(oid)["status"] == "wymaga_dzialania" and "Oceny Online" in t and w["do_sprawdzenia"] == 0


def test_dopasowanie_nie_zgaduje_po_ogolnej_nazwie(baza, oferta):
    baza.dodaj(oferta(tytul="Stażysta w dziale IT", firma="Firma Alfa"), "wyslana")
    r = rozpoznaj(mail("Dziękujemy za aplikację", "Dziękujemy za złożenie aplikacji. Szukasz też innych ofert? Stażysta w dziale IT i inne.", "hr@zupelnieinna.pl"))
    assert monitor.dopasuj(baza, r, "Stażysta w dziale IT i inne") == (None, False)
    assert monitor._skrot_firmy("kowalski & gamma") == "kg" and monitor._skrot_firmy("omega") == ""


def test_zalegle_maile_dopasowuja_sie_po_aktualizacji(baza, oferta):
    oid = baza.dodaj(oferta(tytul=PROGRAM, firma="Kowalski & Gamma"), "dostarczona")
    with baza.tx() as c:
        c.execute("INSERT INTO maile(id, czas, nadawca, temat, fragment, klasa, stan, firma, stanowisko, url) VALUES('z','2026-11-05T10:00:00','x@kg.example','Kariera w K&G - Zaproszenie do Oceny Online','zapraszamy','wymaga_dzialania','do_sprawdzenia','Kg','','u')")
    assert monitor.dopasuj_zalegle(baza) == 1 and baza.oferta(oid)["status"] == "wymaga_dzialania"
    assert baza.jeden("SELECT stan, oferta_id FROM maile WHERE id='z'") == {"stan": "przypisany", "oferta_id": oid}


def test_import_historii_i_brak_ponownej_propozycji(cfg, baza, oferta):
    w = _wynik()
    monitor.przetworz(baza, mail("IT Support: pracodawca zapoznał się z Twoją aplikacją.", "pracodawca Alfa Tech Polska zapoznał się z Twoją aplikacją" + STOPKA.replace("1001", "555")), w)
    o = baza.znajdz_url("https://www.pracuj.pl/praca/it-support-warszawa,oferta,555?sug=1")
    assert w["dodane"] == 1 and o["firma"] == "Alfa Tech Polska" and o["status"] == "obejrzana"
    # to samo stanowisko wystawione ponownie pod nowym numerem
    assert baza.znajdz_odcisk(oferta(tytul="IT Support", firma="Alfa Tech Polska", lokalizacja="Warszawa, Wola").odcisk)["id"] == o["id"]


def test_niepewne_dopasowanie_czeka_na_mnie(baza, oferta):
    a = baza.dodaj(oferta(tytul="Staż w dziale IT", firma="Bosch Polska"), "wyslana")
    b = baza.dodaj(oferta(url="https://x.pl/2", tytul="Staż w dziale kadr", firma="Robert Bosch Sp. z o.o.", portal_id="2"), "wyslana")
    w = _wynik()
    monitor.przetworz(baza, mail("Dziękujemy za udział w procesie rekrutacyjnym w firmie Bosch", "Niestety tym razem nie możemy zaprosić Cię.", "notifications@smartrecruiters.com"), w)
    assert w["do_sprawdzenia"] == 1 and {baza.oferta(x)["status"] for x in (a, b)} == {"wyslana"}
    monitor.przypisz(baza, "m1", a, "odmowa")
    assert baza.oferta(a)["status"] == "odmowa" and baza.jeden("SELECT stan FROM maile")["stan"] == "przypisany"


def test_zaproszenie_powiadamia(baza, oferta):
    baza.dodaj(oferta(tytul="Staż IT", firma="Firma S.A."), "wyslana")
    t = monitor.przetworz(baza, mail("Firma S.A. - zaproszenie na rozmowę, stanowisko Staż IT", "Zapraszamy Cię na rozmowę na stanowisko Staż IT. Prosimy o wybór terminu.", "hr@firma.pl", "Firma"), _wynik())
    assert t.startswith("Wymaga działania: Staż IT")


def test_monitor_od_najstarszego_i_bez_powtorek(cfg, baza):
    class Skrzynka:
        def __init__(self): self.otwarte = 0
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def naglowki(self, od): return iter([Mail("2", "2026-11-09T10:00:00", PRACUJ, "", "IT: pracodawca zakończył rekrutację."), Mail("1", "2026-11-05T10:00:00", PRACUJ, "", "IT: Twoja aplikacja jest już u pracodawcy."),
                                             Mail("3", "2026-11-10T10:00:00", "sklep@x.pl", "", "Promocja")])
        def tresc(self, n):
            self.otwarte += 1
            return mail(n.temat, ("zakończył zbieranie aplikacji" if n.id == "2" else "Twoja aplikacja jest już u pracodawcy") + STOPKA, ident=n.id, czas=n.czas)
    s = Skrzynka()
    w = monitor.sprawdz(cfg, baza, s)
    assert w["dodane"] == 1 and s.otwarte == 2                     # maila ze sklepu nie otwiera
    assert [h["na"] for h in baza.historia(1)] == ["wyslana", "dostarczona", "nabor_zamkniety"]
    monitor.sprawdz(cfg, baza, s)
    assert s.otwarte == 2


def test_imap_tylko_do_odczytu():
    from app.config import KATALOG
    k = (KATALOG / "app/mail/klient.py").read_text(encoding="utf-8")
    assert "readonly=True" in k and "gmail.readonly" in k and "BODY.PEEK[]" in k
    for zle in ('"store"', '"copy"', '"expunge"', ".store(", ".append(", "gmail.modify", "gmail.send", "/trash"):
        assert zle not in k.replace("wyn.append(", ""), zle
