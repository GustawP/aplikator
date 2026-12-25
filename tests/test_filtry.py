from datetime import date

import pytest

from app.filtry import ocen

DZIS = date(2026, 12, 24)


@pytest.mark.parametrize("tytul,umowa,poziom,kat,prio", [
    ("Stażysta / Stażystka w Dziale IT (Service Desk)", ["umowa zlecenie"], ["praktykant / stażysta"], "helpdesk", 1),
    ("Płatny staż w dziale IT - .NET developer w obszarze PLM (k/m)", ["umowa zlecenie"], ["praktykant / stażysta"], "backend", 1),
    ("Trainee AI Engineer (F/M)", ["umowa zlecenie"], ["praktykant / stażysta"], "ml", 1),
    ("Stażystka / Stażysta | Młodszy Tester / Młodsza Testerka", ["umowa zlecenie"], ["praktykant / stażysta"], "qa", 1),
    ("Sales Systems & Reporting Intern", ["umowa zlecenie"], ["praktykant / stażysta"], "dane", 1),
    ("Staż z Omegą w Dziale Księgowości", ["umowa o pracę"], ["praktykant / stażysta"], "finanse", 2),      # staż na UoP przechodzi
    ("Helpdesk (Junior) Specialist", ["umowa zlecenie"], ["młodszy specjalista (junior)"], "helpdesk", 1),      # zwykłe zlecenie w IT
])
def test_przechodzi(cfg, oferta, tytul, umowa, poziom, kat, prio):
    w = ocen(oferta(tytul=tytul, umowa=umowa, poziom=poziom), cfg, DZIS)
    assert w.przeszla, w.powod
    assert (w.kategoria, w.priorytet) == (kat, prio)


@pytest.mark.parametrize("zmiany,fragment", [
    (dict(tytul="Data Analyst", umowa=["umowa o pracę"], poziom=["specjalista (mid)"]), "bez stażu i zlecenia"),
    (dict(tytul="Python Developer", umowa=["kontrakt B2B"], poziom=["specjalista (mid)"]), "bez stażu i zlecenia"),
    (dict(tytul="Senior Data Engineer", umowa=["umowa zlecenie"], poziom=["starszy specjalista (senior)"]), "większym doświadczeniem"),
    (dict(tytul="Staż w dziale IT", lokalizacja="Kraków"), "Poza Warszawą"),
    (dict(tytul="Stażysta w Dziale Marketingu"), "Poza Twoimi branżami"),
    (dict(tytul="Accounts Payable Intern with French"), "Wymagany język: francuski"),
    (dict(tytul="Biostatistics Intern (PhD)"), "doktorant"),
    (dict(tytul="Staż IT", wygasa="2026-12-01T22:59:59Z"), "wygasło"),
    (dict(tytul="Staż IT", zakonczona=True), "zakończony"),
    (dict(tytul="Młodszy Księgowy", umowa=["umowa zlecenie"], poziom=["młodszy specjalista (junior)"]), "to nie jest staż"),
    (dict(tytul="Internal Control Testing Manager", poziom=["praktykant / stażysta"]), "kierownicze"),
])
def test_odrzuca_z_powodem(cfg, oferta, zmiany, fragment):
    w = ocen(oferta(**zmiany), cfg, DZIS)
    assert not w.przeszla and fragment in w.powod, w.powod


def test_zdalna_spoza_warszawy_przechodzi(cfg, oferta):
    assert ocen(oferta(lokalizacja="Kraków", zdalna=True, tryb="praca zdalna"), cfg, DZIS).przeszla


def test_ryzyka_nie_odrzucaja_oferty(cfg, oferta):
    o = oferta(tresc="Your anticipated graduation date is between December 2027 and July 2028. German is a plus.")
    w = ocen(o, cfg, DZIS)
    assert w.przeszla
    assert any("później" in r for r in w.ryzyka) and any("niemiecki" in r.lower() for r in w.ryzyka)


def test_historia_firmy_to_nie_wymagane_doswiadczenie(cfg, oferta):
    o = oferta(tresc="We are a leader with over 30 years of experience.")
    assert not any("doświadczenie" in r for r in ocen(o, cfg, DZIS).ryzyka)


def test_wlasne_slowa_z_konfiguracji(cfg, oferta):
    cfg._ustaw("filtry.wyklucz_w_tytule", ["service desk"])
    assert "wykluczające" in ocen(oferta(), cfg, DZIS).powod
    cfg._ustaw("filtry.wyklucz_w_tytule", [])
    cfg._ustaw("filtry.zawsze_przepusc", ["marketing"])
    assert ocen(oferta(tytul="Staż w marketingu"), cfg, DZIS).przeszla


SAM_OPIS = dict(poziom=["praktykant / stażysta"], tresc="Czym się zajmiesz\n• Wsparcie zespołu w bieżących zadaniach", sekcje={"wymaga": ["Komunikatywność"], "mile_widziane": [], "oczekuje": ["Wsparcie zespołu"], "oferuje": []})


@pytest.mark.parametrize("zmiany,kat,prio", [
    (dict(tytul="Program stażowy „Dobry start”", umowa=["umowa o staż / praktyki"], kategoria_portalu="praca-biurowa-administracja"), "administracja", 2),
    (dict(tytul="Stażystka / Stażysta w Departamencie Rozwoju Produktów", umowa=["umowa o staż / praktyki"], kategoria_portalu="Doradztwo / Konsulting / IT/Telekomunikacja"), "it", 2),
    (dict(tytul="Stażysta / Stażystka", umowa=["umowa zlecenie"], kategoria_portalu=""), "inne", 3),                       # branża nieznana: koniec listy
])
def test_staz_bez_rozpoznanej_branzy_zostaje(cfg, oferta, zmiany, kat, prio):
    w = ocen(oferta(**{**SAM_OPIS, **zmiany}), cfg, DZIS)
    assert w.przeszla and (w.kategoria, w.priorytet) == (kat, prio), (w.powod, w.kategoria)


def test_luzniejszy_filtr_nie_wpuszcza_innych_prac(cfg, oferta):
    # Portal oznaczył poziom jako „praktykant / stażysta”, ale to nie jest staż
    w = ocen(oferta(**{**SAM_OPIS, "tytul": "Operator wózka Heftruck (m/k)", "umowa": ["umowa o pracę"]}), cfg, DZIS)
    assert not w.przeszla and "Nie rozpoznano" in w.powod
    assert not ocen(oferta(**{**SAM_OPIS, "tytul": "Stażysta w dziale marketingu", "umowa": ["umowa o staż / praktyki"]}), cfg, DZIS).przeszla
    cfg._ustaw("filtry.inne_staze", False)
    assert not ocen(oferta(**{**SAM_OPIS, "tytul": "Stażysta / Stażystka", "umowa": ["umowa zlecenie"]}), cfg, DZIS).przeszla


@pytest.mark.parametrize("zdanie,tylko", [
    ("Status studenta/studentki (preferowane kierunki: finanse, ekonomia)", True),
    ("Posiadasz aktualnie status studenta", True),
    ("Active student status (Bachelor's or Master's degree) and availability of min. 30h per week", True),
    ("Currently enrolled in at least the second year of a Bachelor's degree", True),
    ("Jesteś studentem lub studentką kierunku informatycznego", True),
    ("Jesteś studentem ostatnich lat studiów lub absolwentką/absolwentem", False),
    ("Status studenta lub absolwenta uczelni wyższej", False),
    ("Umiejętność pracy z ludźmi", False),
])
def test_status_studenta(oferta, zdanie, tylko):
    from app.filtry import wymaga_studenta
    assert bool(wymaga_studenta(oferta(sekcje={"wymaga": [zdanie], "mile_widziane": [], "oczekuje": [], "oferuje": []}, tresc="Wymagania\n• " + zdanie))) is tylko


def test_status_studenta_jako_atut_i_po_studiach(cfg, oferta):
    from app.filtry import wymaga_studenta
    s = {"wymaga": ["Excel"], "mile_widziane": ["Status studenta informatyki."], "oczekuje": [], "oferuje": []}
    assert wymaga_studenta(oferta(sekcje=s, tresc="Mile widziane\n• Status studenta informatyki.")) == ""
    tylko = dict(sekcje={"wymaga": ["Status studenta"], "mile_widziane": [], "oczekuje": [], "oferuje": []}, tresc="Wymagania\n• Status studenta")
    teraz, potem = ocen(oferta(**tylko), cfg, DZIS), ocen(oferta(**tylko), cfg, date(2027, 3, 10))
    assert teraz.punkty > potem.punkty and any("status" in r.lower() for r in potem.ryzyka) and not any("status" in r.lower() for r in teraz.ryzyka)


@pytest.mark.parametrize("tytul,przechodzi", [
    ("Specjalista ds. sprzedaży partnerskiej IT", False), ("Marketing Performance & Data Assistant", False), ("Operator / Operatorka Systemu Wykrywania Pożarów", False),
    ("IT Support Specialist", True), ("Junior Helpdesk", True), ("Junior Salesforce Developer", True),
])
def test_zlecenia_spoza_it(cfg, oferta, tytul, przechodzi):
    w = ocen(oferta(tytul=tytul, umowa=["umowa zlecenie"], poziom=["młodszy specjalista (junior)"], tresc="Twój zakres obowiązków\n• Praca przy obiektach klienta", sekcje={"wymaga": [], "mile_widziane": [], "oczekuje": [], "oferuje": []}), cfg, DZIS)
    assert w.przeszla is przechodzi, w.powod


def test_staz_dla_magistrantow_lub_doktorantow(cfg, oferta):
    assert ocen(oferta(tytul="AI Scientist - (Internship, Masters or Phd)"), cfg, DZIS).przeszla and not ocen(oferta(tytul="Biostatistics Intern (PhD)"), cfg, DZIS).przeszla
