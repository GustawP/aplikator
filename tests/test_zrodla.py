import json

import pytest

from app.oferta import Oferta, adres_pracuj, kanoniczny
from app.pobieranie import BladPobierania
from app.sources import wszystkie
from app.sources.baza import jsonld, uzupelnij_z_html
from app.sources.facebook import post_na_oferte
from app.sources.firmy import (clinch_lista, erecruiter_szczegoly, phenom_lista, rss_successfactors, sr_lista, sr_szczegoly, workday_lista,
                               workday_szczegoly)
from app.sources.kandydat_api import _stawka, ze_szczegolow
from app.sources.linkedin import z_kart, ze_strony
from app.sources.olx import z_pozycji
from app.sources.pracuj import dane_strony, z_listy
from app.sources.pracuj import ze_szczegolow as pracuj_szczegoly
from conftest import next_data


def test_wszystkie_zrodla_sa_zarejestrowane():
    assert {"pracuj", "linkedin", "justjoin", "rocketjobs", "olx", "talentdays", "jooble", "firmy", "facebook", "alerty_mail", "adresy"} <= set(wszystkie())
    assert list(wszystkie())[:3] == ["pracuj", "firmy", "justjoin"]


def test_pracuj_lista_i_szczegoly():
    g = {"jobTitle": "IT Intern", "companyName": "Firma", "typesOfContract": ["Umowa zlecenie"], "positionLevels": ["Praktykant"], "workModes": ["Praca hybrydowa"], "workSchedules": ["Pełny etat"],
         "offers": [{"partitionId": 7, "offerAbsoluteUri": "https://www.pracuj.pl/praca/x,oferta,7", "displayWorkplace": "Kraków"},
                    {"partitionId": 8, "offerAbsoluteUri": "https://www.pracuj.pl/praca/x,oferta,8", "displayWorkplace": "Warszawa, Wola"}]}
    lista = dane_strony(next_data("jobOffers", {"groupedOffers": [g]}), "jobOffers")
    o = z_listy(lista["groupedOffers"][0])
    assert (o.portal_id, o.lokalizacja) == ("8", "Warszawa, Wola")
    d = {"jobOfferLanguage": {"isoCode": "en"}, "publicationDetails": {"isActive": True}, "attributes": {
        "jobTitle": "IT Intern", "displayEmployerName": "Firma", "workplaces": [{"displayAddress": "Prosta 1, Wola, Warszawa"}],
        "employment": {"typesOfContracts": [{"id": 2, "name": "contract of mandate"}], "workModes": [{"code": "hybrid", "name": "hybrid work"}]},
        "applying": {"applyUrl": "https://www.pracuj.pl/aplikuj/x,oferta,8"}},
        "sections": [{"sectionType": "responsibilities", "title": "Your responsibilities", "model": {"bullets": ["Support users"]}},
                     {"sectionType": "requirements", "title": "Our requirements", "subSections": [
                         {"sectionType": "requirements-expected", "model": {"bullets": ["English B2", "Work 30 hours per week"]}},
                         {"sectionType": "requirements-optional", "title": "Optional", "model": {"bullets": ["SQL"]}}]},
                     {"sectionType": "offered", "title": "What we offer", "model": {"bullets": ["Paid internship"]}},
                     {"sectionType": "benefits", "title": "Benefits", "model": {"items": [{"name": "private medical care"}]}}]}
    o = pracuj_szczegoly(o, d)
    assert o.umowa == ["umowa zlecenie"] and o.jezyk == "en"
    assert o.sekcje["wymaga"][0] == "English B2" and o.sekcje["mile_widziane"] == ["SQL"] and o.sekcje["oczekuje"] == ["Support users"]
    assert o.sekcje["oferuje"] == ["Paid internship", "Benefits:", "private medical care"]
    assert "30 hours" in o.fakty["godziny"] and o.aplikuj["rodzaj"] == "pracuj"


def test_successfactors_rss():
    xml = """<?xml version="1.0"?><rss><channel><item><title><![CDATA[Stażystka/Stażysta - systemy Microsoft (Warszawa, mazowieckie)]]></title>
    <description><![CDATA[<div><h2><b>W ramach stażu:</b></h2><ul><li>wspierasz automatyzację</li></ul><h2><b>Dołącz do nas, jeśli:</b></h2><ul><li>studiujesz</li></ul></div>]]></description>
    <pubDate>Fri, 11 Dec 2026 0:00:00 GMT</pubDate><link>https://kariera.pkobp.pl/job/Warszawa-Staz/1465555733/?feedId=null&amp;utm_source=J2WRSS</link></item></channel></rss>"""
    [o] = rss_successfactors(xml, "PKO Bank Polski")
    assert o.tytul == "Stażystka/Stażysta - systemy Microsoft" and o.lokalizacja == "Warszawa, mazowieckie" and o.portal_id == "1465555733"
    assert o.sekcje["oczekuje"] == ["wspierasz automatyzację"] and o.sekcje["wymaga"] == ["studiujesz"]
    assert o.opublikowano.startswith("2026-12-11") and "utm" not in o.url


def test_workday():
    f = {"nazwa": "ING", "adres": "https://ing.wd3.myworkdayjobs.com/ICSGBLCOR"}
    [o] = workday_lista({"jobPostings": [{"title": "Staż z Lwem", "externalPath": "/job/PB_Cen_Warszawa/Staz_REQ-1", "locationsText": "2 Locations", "postedOn": "Posted 3 Days Ago", "bulletFields": ["REQ-1"]}]}, f)
    assert o.url == "https://ing.wd3.myworkdayjobs.com/ICSGBLCOR/job/PB_Cen_Warszawa/Staz_REQ-1" and o.lokalizacja == ""
    o = workday_szczegoly(o, {"jobPostingInfo": {"title": "Staż z Lwem", "location": "PB_Cen_Katowice", "additionalLocations": ["PB_Cen_Warszawa (ul. Puławska 2)"], "canApply": True, "timeType": "Variable time",
                              "jobDescription": "<p><b>Forma zatrudnienia:</b> umowa zlecenie na okres 6 miesięcy</p><p><b>Twoje zadania</b></p><ul><li>wspierasz</li></ul><p><b>Nasze oczekiwania</b></p><ul><li>znasz Excel</li></ul>"}})
    assert "Warszawa" in o.lokalizacja and o.umowa == ["umowa zlecenie"] and o.sekcje["oczekuje"] == ["wspierasz"] and o.sekcje["wymaga"] == ["znasz Excel"]


def test_smartrecruiters():
    [o] = sr_lista({"content": [{"id": "74", "name": "Płatny staż IT", "location": {"city": "Warszawa", "remote": False, "hybrid": True}, "experienceLevel": {"id": "internship"}, "company": {"identifier": "BoschGroup"}, "releasedDate": "2026-12-22"}]}, "Bosch")
    o = sr_szczegoly(o, {"active": True, "applyUrl": "https://jobs.smartrecruiters.com/x", "jobAd": {"sections": {
        "jobDescription": {"text": "<p>Twój zakres obowiązków:</p><ul><li>pisanie skryptów</li></ul>"},
        "qualifications": {"text": "<p><strong>Profil:</strong></p><ul><li>Studiujesz informatykę</li></ul>"},
        "additionalInformation": {"text": "<p><strong>Benefity:</strong></p><ul><li>Płatny staż w oparciu o umowę zlecenie.</li></ul>"}}}})
    assert o.sekcje["oczekuje"] == ["pisanie skryptów"] and o.sekcje["wymaga"] == ["Studiujesz informatykę"] and o.umowa == ["umowa zlecenie"]


def test_phenom_i_clinch():
    d = {"refineSearch": {"data": {"jobs": [{"jobSeqNo": "PMI37087", "title": "AI & Digital Internship", "city": "Krakow", "multi_location": ["Krakow, Poland", "Warszawa, Poland"], "postedDate": "2026-12-18T13:25:15.000+0000"}]}}}
    [o] = phenom_lista(d, {"nazwa": "PMI", "adres": "https://join.pmicareers.com"})
    assert o.lokalizacja == "Warszawa, Poland" and o.url.endswith("/job/PMI37087")
    html = """<table><tr role="link" data-job-url="x"><td><a href="https://careers.lionbridge.com/jobs/game-playtester-warszawa">Game Playtester</a></td>
      <td class="job-search-results-location">Warszawa, Województwo mazowieckie, Poland</td></tr></table>"""
    [o] = clinch_lista(html, {"nazwa": "Lionbridge", "adres": "https://careers.lionbridge.com/jobs/search"})
    assert o.tytul == "Game Playtester" and "Warszawa" in o.lokalizacja


def test_erecruiter():
    html = """<html><head><title>Data Quality Intern, UNIQA, Warszawa</title></head><body><p><strong>Forma zatrudnienia:</strong> umowa zlecenie</p><h2>Twoje codzienne zadania</h2><ul><li>kontrola danych</li></ul>
      <h2>Twoje doświadczenie i umiejętności</h2><ul><li>SQL</li></ul><p><strong>Dodatkowy plus, jeśli:</strong></p><ul><li>znasz Python</li></ul><h2>Specjalnie dla Ciebie mamy</h2><ul><li>opiekę medyczną</li></ul></body></html>"""
    o = erecruiter_szczegoly(Oferta(url="https://skk.erecruiter.pl/Offer.aspx?oid=1", tytul="", firma="UNIQA"), html)
    assert o.tytul == "Data Quality Intern" and o.lokalizacja == "Warszawa" and o.umowa == ["umowa zlecenie"]
    assert o.sekcje == {"wymaga": ["SQL"], "mile_widziane": ["znasz Python"], "oczekuje": ["kontrola danych"], "oferuje": ["opiekę medyczną"]}


def test_linkedin():
    lista = """<ul><li><div class="base-card" data-entity-urn="urn:li:jobPosting:4496283552"><h3 class="base-search-card__title"> Junior IT Specialist - Internship </h3>
      <h4 class="base-search-card__subtitle"><a>Ricoh Poland</a></h4><span class="job-search-card__location">Warszawa</span><time datetime="2026-12-01"></time></div></li></ul>"""
    [o] = z_kart(lista)
    assert (o.portal_id, o.firma, o.opublikowano) == ("4496283552", "Ricoh Poland", "2026-12-01")
    strona = """<div><ul><li class="description__job-criteria-item"><h3>Poziom w hierarchii</h3><span>Staż</span></li></ul><button data-tracking-control-name="public_jobs_apply-link-offsite_x">Aplikuj</button>
      <div class="show-more-less-html__markup"><strong>Nasze wymagania:<br><br></strong><ul><li>Student</li></ul><strong>Co oferujemy:<br></strong><ul><li>Umowa zlecenia.</li></ul></div></div>"""
    o = ze_strony(o, strona)
    assert o.poziom == ["staż"] and o.sekcje["wymaga"] == ["Student"] and o.umowa == ["umowa zlecenie"] and o.aplikuj["rodzaj"] == "strona"


def test_olx_i_kandydat_api():
    o = z_pozycji({"id": 5, "url": "https://www.olx.pl/oferta/praca/x-ID5.html", "title": "Stażysta w zespole wsparcia", "description": "Wymagania:<br>- student<br>Wyślij CV na adres rekrutacja@firma.pl",
                   "location": {"city": {"name": "Warszawa"}}, "business": True, "params": [{"key": "agreement", "value": {"key": ["practice", "zlecenie"], "label": "x"}}, {"key": "salary", "value": {"from": 30, "to": 35, "type": "hourly"}}]})
    assert o.umowa == ["umowa o staż / praktyki", "umowa zlecenie"] and o.stawka == "30–35 zł / godz." and o.aplikuj == {"rodzaj": "email", "adres": "rekrutacja@firma.pl", "strona": o.url}
    assert _stawka([{"currencySource": "original", "currency": "PLN", "from": 5275, "to": 5275, "fromPerUnit": 31.4, "toPerUnit": 31.4, "unit": "Hour"}]) == "31,40 zł / godz."
    o = ze_szczegolow(Oferta(url="https://justjoin.it/job-offer/x", tytul="Intern"), {"employmentTypes": [{"type": "mandate_contract", "unit": "month"}], "workplaceType": "remote", "experienceLevel": "intern", "city": "Kraków",
                      "locations": [{"city": "Warszawa"}], "body": "<p><strong>Your responsibilities:</strong></p><ul><li>build</li></ul>", "isActive": True, "applyUrl": "https://firma.pl/apply"})
    assert o.lokalizacja == "Warszawa" and o.zdalna and o.sekcje["oczekuje"] == ["build"] and o.aplikuj["adres"] == "https://firma.pl/apply"


def test_jsonld_i_adres_iod_nie_jest_adresem_do_cv():
    d = {"@type": "JobPosting", "title": "Tester", "description": "<b>What You Will Do</b><ul><li>Review texts</li></ul>" + "x" * 200 + "<p>Administrator danych: iod@firma.pl</p>",
         "hiringOrganization": {"name": "Firma"}, "jobLocation": {"address": {"addressLocality": "Warszawa"}}, "employmentType": "INTERN"}
    html = f'<script type="application/ld+json">{json.dumps(d)}</script>'
    o = uzupelnij_z_html(Oferta(url="https://firma.pl/oferta/1", tytul=""), html)
    assert jsonld(html)["title"] == "Tester" and o.lokalizacja == "Warszawa" and o.poziom == ["staż"] and o.aplikuj["rodzaj"] == "strona"


def test_facebook_odroznia_ogloszenie_od_szukajacego():
    assert post_na_oferte("<div>Firma szuka stażysty do działu IT w Warszawie. Umowa zlecenie, helpdesk, od zaraz.</div>", "https://fb/posts/1", "Praca IT")
    assert not post_na_oferte("<div>Szukam stażu w IT w Warszawie, jestem studentem informatyki i znam Python.</div>", "https://fb/posts/2", "Praca IT")


def test_adres_kanoniczny():
    assert kanoniczny("https://pl.linkedin.com/jobs/view/junior-it-at-ricoh-4496283552?position=1&trackingId=x") == "https://www.linkedin.com/jobs/view/4496283552"
    assert kanoniczny("https://www.pracuj.pl/praca/a-b-warszawa,oferta,1005287504?sug=list_top&s=1") == "https://www.pracuj.pl/praca/oferta,1005287504"
    # pod samym numerem Pracuj.pl pokazuje ogólną listę, więc do otwierania służy adres z napisem przed numerem
    assert adres_pracuj("https://pracuj.pl/praca/a-b-warszawa,oferta,1005287504?sendid=x&utm_source=y") == "https://www.pracuj.pl/praca/a-b-warszawa,oferta,1005287504"
    assert adres_pracuj(kanoniczny("https://www.pracuj.pl/praca/a-b-warszawa,oferta,1005287504")) == "https://www.pracuj.pl/praca/x,oferta,1005287504"
    assert adres_pracuj("https://firma.pl/praca/oferta,1005287504") == adres_pracuj("https://www.pracuj.pl/praca/warszawa;wp") == adres_pracuj("") == ""


def _poz(slug, poziom, umowa, tryb="office", miasto="Warszawa"):
    return {"slug": slug, "title": slug, "companyName": "F", "city": miasto, "workplaceType": tryb, "experienceLevel": poziom,
            "employmentTypes": [{"type": umowa}], "category": {"key": "support"}}


def test_kandydat_api_szuka_szerzej(cfg):
    from app.sources.kandydat_api import JustJoin
    zap = []

    class Pob:
        def json(self, u, **k):
            zap.append(u)
            if "junior" in u and "city" not in u:
                raise BladPobierania("portal odmówił")
            if "junior" in u:
                p = [_poz("junior-zlecenie", "junior", "mandate_contract"), _poz("junior-etat", "junior", "permanent")]
            elif "city" in u:
                p = [_poz("staz", "intern", "internship")]
            else:
                p = [_poz("staz", "intern", "internship"), _poz("staz-zdalny", "intern", "internship", "remote", "Wrocław"), _poz("staz-krakow", "intern", "internship", "office", "Kraków")]
            return {"data": p, "meta": {"totalItems": len(p)}}
    z = JustJoin(cfg, Pob())
    o = {x.portal_id: x for x in z.lista()}
    assert list(o) == ["staz", "junior-zlecenie", "staz-zdalny"] and o["staz-zdalny"].zdalna and len(zap) == 4
    assert o["staz"].kategoria_portalu == "support" and "portal odmówił" in z.uwagi[0]        # dodatkowe zapytanie nie psuje reszty


def test_kandydat_api_awaria_podstawowego_zapytania(cfg):
    from app.sources.kandydat_api import RocketJobs

    class Pob:
        def json(self, u, **k):
            raise BladPobierania("nie działa")
    with pytest.raises(BladPobierania):
        list(RocketJobs(cfg, Pob()).lista())


def test_jooble_zly_klucz_mowi_co_zrobic(cfg, monkeypatch):
    import httpx

    from app.pobieranie import Pobieracz
    from app.sources.inne import Jooble
    monkeypatch.setenv("JOOBLE_KLUCZ", "klucz-z-usa")
    monkeypatch.setattr("app.pobieranie.time.sleep", lambda s: None)
    p = Pobieracz(cfg, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403))), bez_przerw=True)
    with pytest.raises(BladPobierania, match="pl.jooble.org/api/about") as e:
        list(Jooble(cfg, p).lista())
    assert "klucz-z-usa" not in str(e.value)


def test_talent_days_gdy_lista_powstaje_w_przegladarce(cfg):
    from app.sources.inne import TalentDays
    tryby = []

    class Pob:
        def tekst(self, u, przegladarka="auto", **k):
            tryby.append(przegladarka)
            return '<a href="/praca-i-staz/staz-it-123">Staż IT</a>' if przegladarka == "tak" else "<div id=app></div>"
    cfg._ustaw("zrodla.talentdays.strony", ["https://talentdays.pl/oferty-pracy-i-stazy/warszawa"])
    assert [o.tytul for o in TalentDays(cfg, Pob()).lista()] == ["Staż IT"] and tryby == ["auto", "tak"]


def test_adres_bez_sledzenia_w_alertach():
    assert kanoniczny("https://kariera.pkobp.pl/job/Warszawa-Sta%C5%BC/1440478133/?from=email&refererid=1") == kanoniczny("https://kariera.pkobp.pl/job/Warszawa-Sta%C5%BC/1440478133/")
