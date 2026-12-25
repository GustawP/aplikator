"""Składa CV pod konkretną ofertę. Fakty pochodzą wyłącznie z Master CV.

Kolejność i wybór punktów zależą od ogłoszenia. Model językowy może przeredagować punkt,
ale każda zmiana przechodzi kontrolę: nowa liczba, narzędzie albo wymaganie z ogłoszenia,
którego nie ma w Master CV, cofa punkt do wersji oryginalnej i trafia na listę braków.
"""
from __future__ import annotations

import html
import re
from typing import Any

from . import wiadomosc as wmod
from .kontrola import Kontrola
from .llm import LISTA, LLM, TEKST, ZASADA_DANYCH, BladLLM, obiekt, opakuj
from .mastercv import MasterCV, t
from .oferta import Oferta
from .text import czysc, norm, slowa, ten_sam_rdzen

TYTULY = {
    "pl": {"podsumowanie": "O mnie", "doswiadczenie": "Doświadczenie", "projekty": "Projekty programistyczne", "studia": "Ze studiów",
           "wyksztalcenie": "Wykształcenie", "umiejetnosci": "Umiejętności", "organizacyjne": "Projekty organizacyjne", "kursy": "Kursy i uprawnienia",
           "zainteresowania": "Zainteresowania", "dodane": "Dodatkowo", "dodatkowe": "Informacje dodatkowe"},
    "en": {"podsumowanie": "About me", "doswiadczenie": "Experience", "projekty": "Software projects", "studia": "From my studies",
           "wyksztalcenie": "Education", "umiejetnosci": "Skills", "organizacyjne": "Organisational projects", "kursy": "Courses and certificates",
           "zainteresowania": "Interests", "dodane": "Additional", "dodatkowe": "Additional information"},
}

# Znane narzędzia i umiejętności, których szukamy w ogłoszeniach, żeby pokazać braki
TERMINY = [x.strip() for x in """Active Directory|Entra ID|Microsoft 365|Office 365|Microsoft Intune|Intune|PowerShell|Bash|TCP/IP|DNS|DHCP|VPN|VLAN|BitLocker|MFA|GPO|
Exchange Online|SharePoint|Microsoft Teams|MDM|Windows Server|Windows 10|Windows 11|VMware|Hyper-V|Citrix|ServiceNow|Jira|Confluence|ITIL|Zendesk|
Power BI|Power Query|Power Automate|Power Apps|DAX|VBA|Tableau|Looker|Qlik|Excel|PowerPoint|MS Office|Microsoft Office|Google Sheets|SAP|SAP S/4HANA|ABAP|Salesforce|ERP|CRM|
SQL|T-SQL|PL/SQL|MSSQL|MS SQL|PostgreSQL|MySQL|MariaDB|MongoDB|Oracle|Snowflake|BigQuery|Databricks|Spark|Hadoop|Kafka|Airflow|dbt|ETL|
Python|pandas|NumPy|scikit-learn|PyTorch|TensorFlow|Keras|MLflow|LangChain|LLM|RAG|NLP|OpenAI|Hugging Face|Jupyter|Dataiku|Matplotlib|SAS|SPSS|Matlab|
C#|.NET|ASP.NET|Entity Framework|Blazor|WPF|Java|Spring|Spring Boot|Kotlin|C++|Go|Rust|PHP|Laravel|Ruby|Scala|JavaScript|TypeScript|React|Angular|Vue|Node.js|HTML|CSS|
FastAPI|Flask|Django|REST|REST API|GraphQL|gRPC|SOAP|XML|JSON|Swagger|Postman|SoapUI|Selenium|Cypress|Playwright|JUnit|pytest|Robot Framework|TestRail|
Docker|Kubernetes|Helm|Terraform|Ansible|Jenkins|GitLab|GitLab CI|GitHub Actions|Azure DevOps|Azure|AWS|GCP|Google Cloud|Linux|Git|CI/CD|SonarQube|Grafana|Prometheus|
n8n|Make|Zapier|UiPath|RPA|WEBCON|Low-Code|Scrum|Agile|Kanban|Figma|UML|BPMN|SOLID|
Comarch|Comarch Optima|Symfonia|Enova|Płatnik|JPK|KSeF|IFRS|MSSF|KYC|AML|OSINT|Bloomberg""".replace("\n", "").split("|") if x.strip()]


def _w_tekscie(termin: str, n: str) -> bool:
    return re.search(r"(?<![a-z0-9+#.])" + re.escape(norm(termin)) + r"(?![a-z0-9+#]|\.[a-z])", n) is not None


_NAZWY = [(re.compile(a, re.I), b) for a, b in [
    (r"^(microsoft|ms)( office)? (excel|word|powerpoint|outlook|access|teams|sharepoint)$", r"\3"), (r"^(microsoft|ms) office( .*)?$|^office 365$|^pakiet (ms )?office$", "MS Office"),
    (r"^(react|vue|angular|node)\.?js$", r"\1"), (r"^(restful?|rest) api$", "REST API"), (r"^(microsoft )?power ?bi$", "Power BI"), (r"^(sci-?kit|sklearn).*$", "scikit-learn")]]
_LADNIE = {"excel": "Excel", "word": "Word", "powerpoint": "PowerPoint", "outlook": "Outlook", "access": "Access", "teams": "Teams", "sharepoint": "SharePoint",
           "react": "React", "vue": "Vue", "angular": "Angular", "node": "Node.js"}


def nazwa_narzedzia(x: str) -> str:
    """'Microsoft Office Excel' i 'MS Excel' to po prostu Excel, a 'React.js' to React."""
    x = czysc(x)
    for wz, na in _NAZWY:
        if wz.match(x):
            x = wz.sub(na, x)
            break
    return _LADNIE.get(x.lower(), x)


def wymagane_terminy(o: Oferta) -> list[str]:
    """Narzędzia wymienione w ogłoszeniu (lista technologii z portalu i znane nazwy z treści wymagań)."""
    tresc = norm(" \n ".join(o.sekcje.get("wymaga", []) + o.sekcje.get("mile_widziane", []) + o.sekcje.get("oczekuje", []) + [o.tytul]))
    wyn = [nazwa_narzedzia(x) for x in o.technologie if 1 < len(x) <= 40]
    for x in TERMINY:
        if _w_tekscie(x, tresc) and not any(nazwa_narzedzia(x) == y for y in wyn) and not any(norm(x) == norm(y) or norm(x) in norm(y).split() for y in wyn):
            # "GO" i "Make" to także zwykłe słowa: wymagamy pisowni jak w nazwie
            if x in ("Go", "Make", "R") and not re.search(rf"(?<!\w){re.escape(x)}(?!\w)", " ".join(o.sekcje.get("wymaga", []) + o.sekcje.get("mile_widziane", []))):
                continue
            wyn.append(nazwa_narzedzia(x))
    return list(dict.fromkeys(wyn))[:30]


def braki(o: Oferta, m: MasterCV) -> list[str]:
    """Czego ogłoszenie szuka, a czego nie ma w Master CV."""
    ukryte = set(m.do_nauki)
    return [x for x in wymagane_terminy(o) if not m.zna(x) and x not in ukryte][:14]


# --- Dobór treści regułami ---
# Ile pozycji zostaje przy kolejnych stopniach skracania (0 = najwięcej treści)
_ILE = {
    True: {"projekty": [5, 5, 4, 4, 4, 3, 3, 3, 2, 2], "studia": [5, 4, 4, 3, 3, 3, 2, 2, 2, 1], "org": [3, 2, 2, 2, 1, 1, 1, 1, 1, 0],
           "biuro": [4, 4, 3, 3, 3, 3, 3, 2, 2, 2], "samorzad": [2, 2, 2, 1, 1, 1, 1, 0, 0, 0]},
    False: {"projekty": [5, 4, 4, 3, 3, 2, 2, 2, 1, 1], "studia": [4, 4, 3, 3, 2, 2, 2, 1, 1, 1], "org": [3, 2, 2, 2, 2, 2, 1, 1, 1, 0],
            "biuro": [4, 4, 4, 4, 4, 4, 3, 3, 3, 3], "samorzad": [2, 2, 2, 1, 1, 1, 1, 1, 0, 0]},
}
STOPNIE = 10
TECHNICZNE = ("backend", "ml", "qa", "dane", "it")


def _waga(tagi: list[str], kat: str, tekst: str, ogl: set[str], bazowa: float = 0) -> float:
    w = bazowa + (6 if kat and kat in tagi else 0)
    trafione = {x for x in slowa(tekst) if len(x) > 2 and x in ogl}
    return w + min(5.0, 1.2 * len(trafione))


def _kategoria_cv(kat: str) -> str:
    """Staż z nierozpoznanej branży dostaje CV jak do analiz: dane, dokumenty, praca z regulaminami."""
    return "analizy" if kat == "inne" else kat


def uloz(o: Oferta, m: MasterCV, jezyk: str, ciecie: int = 0) -> dict[str, Any]:
    """Buduje dokument CV. Większe `ciecie` = krótsze CV (dobierane tak, żeby zmieścić się na jednej stronie)."""
    d = m.d
    kat = _kategoria_cv(o.kategoria)
    ile = {k: v[min(ciecie, STOPNIE - 1)] for k, v in _ILE[kat in TECHNICZNE].items()}
    ogl = {x for x in slowa(" ".join([o.tytul, *o.sekcje.get("wymaga", []), *o.sekcje.get("mile_widziane", []), *o.sekcje.get("oczekuje", []), *o.technologie]))}
    os = d["osoba"]
    doc: dict[str, Any] = {
        "jezyk": jezyk, "ciecie": ciecie,
        "naglowek": {"imie_nazwisko": os["imie_nazwisko"],
                     "kontakt": [t(os["miasto"], jezyk), os["telefon"], os["email"], os["linkedin"], os["github"]]},
        "podsumowanie": {"src": "podsumowanie", "tekst": t(d["podsumowanie"], jezyk)},
        "sekcje": [],
    }
    atut = d["atuty"].get(kat)
    if atut:
        doc["podsumowanie"]["tekst"] += " " + t(atut, jezyk)

    # Doświadczenie: role zawsze w kolejności z Master CV i z pełnym okresem
    role = []
    limity = {"biuro": ile["biuro"], "komisja": 2, "kultura": ile["samorzad"], "rada": ile["samorzad"]}
    for r in d["doswiadczenie"]:
        punkty = sorted(r["punkty"], key=lambda p: -_waga(p.get("tagi", []), kat, t(p, jezyk), ogl))[:limity.get(r["id"], 2)]
        role.append({"id": r["id"], "okres": t(r["okres"], jezyk), "rola": t(r["rola"], jezyk), "firma": t(r["firma"], jezyk),
                     "punkty": [{"src": p["id"], "tekst": t(p, jezyk)} for p in punkty]})

    projekty = sorted(d["projekty"], key=lambda p: -_waga(p["tagi"], kat, p["technologie"] + " " + " ".join(t(x, jezyk) for x in p["punkty"]), ogl, p.get("waga", 0)))
    proj = [{"id": p["id"], "nazwa": t(p["nazwa"], jezyk), "technologie": p["technologie"], "link": p.get("link", "") if ciecie < 3 else "",
             "punkty": [{"src": x["id"], "tekst": t(x, jezyk)} for x in p["punkty"]]} for p in projekty[:ile["projekty"]]]

    studia = sorted(d["ze_studiow"], key=lambda s: -_waga(s["tagi"], kat, t(s, jezyk), ogl))
    org = sorted(d["organizacyjne"], key=lambda s: -_waga(s["tagi"], kat, t(s, jezyk), ogl))

    grupy = []
    for g in sorted(d["umiejetnosci"], key=lambda g: (g["id"] == "um.jezyki", -_waga(g["tagi"], kat, " ".join(t(e, jezyk) for e in g["elementy"]), ogl))):
        el = [t(e, jezyk) for e in g["elementy"]]
        el.sort(key=lambda e: 0 if any(x in ogl for x in slowa(e)) else 1)
        grupy.append({"src": g["id"], "nazwa": t(g["nazwa"], jezyk), "tekst": ", ".join(el)})
    if m.znane:
        grupy.insert(len(grupy) - 1, {"src": "um.dodane", "nazwa": TYTULY[jezyk]["dodane"], "tekst": ", ".join(m.znane)})

    ty = TYTULY[jezyk]
    w = d["wyksztalcenie"][0]
    wyk = {"id": "wyksztalcenie", "tytul": ty["wyksztalcenie"], "rodzaj": "role",
           "pozycje": [{"id": "edu", "okres": t(w["okres"], jezyk), "rola": t(w["szkola"], jezyk), "firma": "", "punkty": [{"src": "edu", "tekst": t(w["opis"], jezyk)}]}]}
    sek = {
        "doswiadczenie": {"id": "doswiadczenie", "tytul": ty["doswiadczenie"], "rodzaj": "role", "pozycje": role},
        "projekty": {"id": "projekty", "tytul": ty["projekty"], "rodzaj": "projekty", "pozycje": proj},
        "studia": {"id": "studia", "tytul": ty["studia"], "rodzaj": "lista", "pozycje": [{"src": s["id"], "tekst": t(s, jezyk)} for s in studia[:ile["studia"]]]},
        "umiejetnosci": {"id": "umiejetnosci", "tytul": ty["umiejetnosci"], "rodzaj": "grupy", "pozycje": grupy},
        "organizacyjne": {"id": "organizacyjne", "tytul": ty["organizacyjne"], "rodzaj": "lista", "pozycje": [{"src": s["id"], "tekst": t(s, jezyk)} for s in org[:ile["org"]]]},
    }
    kolejnosc = ["projekty", "doswiadczenie"] if kat in TECHNICZNE else ["doswiadczenie", "projekty"]
    doc["sekcje"] = [x for x in [wyk, *(sek[k] for k in kolejnosc), sek["studia"], sek["umiejetnosci"], sek["organizacyjne"]] if x["pozycje"]]
    doc["stopka"] = [{"src": "kursy", "tytul": ty["kursy"], "tekst": t(d["kursy"], jezyk)}]
    if ciecie < 8:
        doc["stopka"].append({"src": "zainteresowania", "tytul": ty["zainteresowania"], "tekst": t(d["zainteresowania"], jezyk)})
    doc["klauzula"] = t(d["klauzula"], jezyk)
    return doc


# --- Dostęp do tekstów w dokumencie ---
def teksty(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Wszystkie edytowalne fragmenty dokumentu (słowniki z polami src i tekst)."""
    wyn = [doc["podsumowanie"]]
    for s in doc["sekcje"]:
        for p in s["pozycje"]:
            wyn += p["punkty"] if "punkty" in p else [p]
    return wyn + doc.get("stopka", [])


def zmien_tekst(doc: dict[str, Any], src: str, nowy: str) -> bool:
    """Zmienia jeden fragment. Pusty tekst usuwa punkt z CV."""
    for x in teksty(doc):
        if x["src"] == src:
            x["tekst"] = czysc(nowy)
            x["edytowane"] = True
            break
    else:
        return False
    if not czysc(nowy) and src != "podsumowanie":
        for s in doc["sekcje"]:
            for p in s["pozycje"]:
                if "punkty" in p:
                    p["punkty"] = [q for q in p["punkty"] if q["tekst"]]
            s["pozycje"] = [p for p in s["pozycje"] if s["rodzaj"] == "role" or p.get("punkty") or p.get("tekst")]
        doc["sekcje"] = [s for s in doc["sekcje"] if s["pozycje"]]
        doc["stopka"] = [x for x in doc.get("stopka", []) if x["tekst"]]
    return True


# --- Kontrola względem Master CV ---
_ZWYKLE = set(slowa("""a i o w z na do od za po dla przy pod nad przez oraz lub albo ale jako jest są być się to ten ta te tego tej tym których który która które także też
 m.in w tym ze przed bez między jak co gdzie kiedy już jeszcze więcej mój moje moim moich mam mogę chcę praca pracy pracę zespół zespole zespołu projekt projektu projekcie
 the a an and or of to in for with on at by from as is are be was were my i we our this that these which also including during into using within through while
 student studia nauka doświadczenie umiejętności rozwój obszar zakres zadania codziennie bieżące różne nowe dobre bardzo szybko chętnie stanowisko staż stażu praktyki
 work working experience skills learning student team project area day new good role internship position
 bo żeby aby ponieważ gdyż więc dlatego także również też lub albo czy który która które których którym którą dzięki jako gdzie because which also through"""))


def nowe_slowa(tekst: str, m: MasterCV) -> list[str]:
    """Słowa, których nie ma w Master CV (z pominięciem zwykłych spójników i ogólników)."""
    wyn = []
    for x in slowa(tekst):
        if x in _ZWYKLE or x in m.slownik or len(x) < 2:
            continue
        if any(ten_sam_rdzen(x, z) for z in m.slownik):
            continue
        wyn.append(x)
    return list(dict.fromkeys(wyn))


# Zwroty z wiadomości, które nie są twierdzeniami o Tobie
_GRZECZNOSCI = set(slowa("""dzień dobry aplikuję jestem na ostatnim roku kończę mogę zacząć od zaraz pracować do pełnego etatu chętnie opowiem więcej rozmowie pozdrawiam ogłoszenia
 znam jeszcze chcę się tego nauczyć gotów zacząć od razu szanowni państwo poważaniem proszę kontakt interesuje zainteresowała oferta ofertę państwa firmie
 dear hiring team applying position am in final year can start immediately up to full time would be glad tell you more interview kind regards have not worked yet
 ready learning right away best sincerely looking forward hearing from please contact offer interested interests role company"""))


def nowe_w_wiadomosci(tekst: str, m: MasterCV, dozwolone: str) -> list[str]:
    """Słowa z wiadomości, których nie ma w Master CV ani w nazwie stanowiska, w oryginalnej pisowni."""
    ok = set(slowa(dozwolone)) | _GRZECZNOSCI
    nowe = [x for x in nowe_slowa(tekst, m) if x not in ok and not any(ten_sam_rdzen(x, y) for y in _GRZECZNOSCI)]
    return list(dict.fromkeys(jak_w_tekscie(x, tekst) for x in nowe))


def jak_w_tekscie(slowo: str, tekst: str) -> str:
    """Słowo w pisowni z tekstu: kontrola porównuje bez polskich znaków i wielkich liter."""
    return next((w for w in re.findall(r"[\w.+#/-]+", tekst) if slowo in slowa(w)), slowo).strip(".,")


def niepoparte(tekst: str, wzor: str, m: MasterCV, o: Oferta) -> list[str]:
    """Twierdzenia, których Master CV nie potwierdza: nowe liczby, narzędzia i wymagania z ogłoszenia."""
    zle: list[str] = []
    liczby_ok = set(re.findall(r"\d+(?:[.,]\d+)?", wzor + " " + " ".join(m._wszystkie_teksty())))
    zle += [x for x in re.findall(r"\d+(?:[.,]\d+)?", tekst) if x not in liczby_ok]
    n = norm(tekst)
    zle += [x for x in wymagane_terminy(o) + TERMINY if _w_tekscie(x, n) and not m.zna(x)]
    ogl = set(slowa(" ".join(o.sekcje.get("wymaga", []) + o.sekcje.get("mile_widziane", []))))
    for x in nowe_slowa(tekst, m):
        # nowe słowo z wymagań ogłoszenia to przypisanie sobie wymagania
        if len(x) > 3 and x in ogl and x not in zle:
            zle.append(x)
    return list(dict.fromkeys(zle))


# --- Redakcja przez model językowy ---
_SCHEMAT_CV = obiekt(podsumowanie=TEKST, punkty={"type": "array", "items": obiekt(id=TEKST, tekst=TEKST)}, wiadomosc=TEKST, temat=TEKST)


def _system(kto: str, jezyk: str, maks: int = 0) -> str:
    j = "po polsku" if jezyk == "pl" else "in British English"
    dlugosc = f"3-4 krótkie zdania, razem najwyżej {maks - 130} znaków, bo formularz ma limit" if maks else "60-110 słów"
    return f"""Redagujesz CV i krótką wiadomość do jednej oferty. Kandydat: {kto}. Pisz {j}.
{ZASADA_DANYCH}
Program sprawdza każde słowo i odrzuca zdania, które mówią więcej niż Master CV. Dlatego:
- Wolno zmienić kolejność, skrócić, połączyć i nazwać tę samą rzecz słowem z ogłoszenia, np. „wsparcie użytkowników” zamiast „pomoc dla użytkowniczki”.
- Punkt opisuje tylko to, co jest w nim samym albo w tej samej pracy lub projekcie. Nie przenoś rzeczy między pracami i projektami.
- Nie dopisuj nowych zadań („archiwizacja”, „obsługa zapytań”, „testy jednostkowe”), ocen („krytyczne błędy”, „biznesowy”, „złożony”), efektów („usprawniłem”,
  „wyeliminowałem”), narzędzi, liczb, dat, firm, certyfikatów ani lat doświadczenia. „Biegle” tylko o angielskim.
- Każdy punkt ma swoje id. Punkty, których nie warto zmieniać, pomiń.
- Podsumowanie: 2-3 krótkie zdania, każde o jednej rzeczy: studia, jedna praca albo jeden projekt. Bez przymiotników typu „zmotywowany” czy „dynamiczny”.
- Wiadomość: {dlugosc}. Zaczyna się od „Dzień dobry,” (po angielsku „Dear Hiring Team,”), mówi, na jakie stanowisko aplikuje, podaje dwa konkretne powody,
  każdy w osobnym zdaniu o jednej pracy albo jednym projekcie, i dostępność: od zaraz, do pełnego etatu. Bez pochlebstw dla firmy i bez podpisu, doda go program.
- Temat: krótki temat e-maila z nazwą stanowiska."""


def _uprzejmosci(o: Oferta) -> str:
    return " ".join(_GRZECZNOSCI) + f" {o.tytul} {o.firma}"


_DLUGOSC = "za krótkie albo za długie"


def sprawdz_tekst(src: str, tekst: str, wzor: str, m: MasterCV, o: Oferta, k: Kontrola) -> tuple[str, list[str]]:
    """Tekst od modelu bez zmyśleń i to, co wypadło. Pusty tekst: zostaje wersja z Master CV.
    src: identyfikator punktu (wypada cały), „podsumowanie” albo „wiadomosc” (wypadają pojedyncze zdania)."""
    if src == "wiadomosc":
        tyt = norm(o.tytul + " " + o.firma)
        t, zle = k.bez_zmyslen(tekst, _uprzejmosci(o), lambda z: [x for x in niepoparte(z, "", m, o) if norm(x) not in tyt])
        # musi zostać: na co aplikujesz i co najmniej dwa zdania o Tobie
        pelna = re.search(r"aplik|zglasz|ubiega|apply", norm(t)) and len(re.findall(r"[.!?](?:\s|$)", t)) >= 3 and len(t) >= 200
        return (t if pelna else ""), zle or ([] if pelna else ["za krótka"])
    if src == "podsumowanie":
        t, zle = k.bez_zmyslen(tekst, "", lambda z: niepoparte(z, wzor, m, o))
        pelne = len(re.findall(r"[.!?](?:\s|$)", t)) >= 2 and 110 <= len(t) <= 1.6 * len(wzor)
        return (t if pelne else ""), zle or ([] if pelne else [_DLUGOSC])
    zle = niepoparte(tekst, wzor, m, o) + k.punkt(src, tekst) + (["za długi tekst"] if len(tekst) > max(60, 1.6 * len(wzor)) else [])
    return ("" if zle else tekst), list(dict.fromkeys(zle))


def zredaguj(doc: dict[str, Any], o: Oferta, m: MasterCV, llm: LLM) -> tuple[dict[str, Any], dict[str, str], list[str]]:
    """Zwraca (dokument, {temat, wiadomosc}, cofnięte twierdzenia). Odrzucone fragmenty model poprawia raz, a potem zostaje tekst z Master CV."""
    jezyk, k, maks = doc["jezyk"], Kontrola(m), wmod.limit(o.aplikuj.get("rodzaj", ""))
    punkty = {x["src"]: x["tekst"] for x in teksty(doc) if x["src"] in m.po_id or x["src"] == "podsumowanie"}
    lista = "\n".join(f"[{i}] {v}" for i, v in punkty.items())
    um = "\n".join(f"{x['nazwa']}: {x['tekst']}" for s in doc["sekcje"] if s["id"] == "umiejetnosci" for x in s["pozycje"])
    pytanie = f"Stanowisko: {o.tytul}\nFirma: {o.firma}\n\nPUNKTY MASTER CV\n{lista}\n\nUMIEJĘTNOŚCI\n{um}\n\n" + opakuj(o.tresc, 9000)
    przyjete: dict[str, str] = {}
    odrzucone: dict[str, list[str]] = {}
    wypadlo: dict[str, dict[str, Any]] = {}
    wiad: dict[str, str] = {}
    uwagi = ""
    for proba in range(2):
        try:
            r = llm.json(_system(m.kto, jezyk, maks), pytanie + uwagi, _SCHEMAT_CV)
        except BladLLM:
            if proba:
                break           # pierwsza odpowiedź już jest, poprawka się nie udała
            raise
        propozycje = [("podsumowanie", r.get("podsumowanie"))] + [(str(p.get("id", "")).strip("[]"), p.get("tekst")) for p in r.get("punkty") or []]
        for src, tekst in propozycje:
            tekst = czysc(tekst)
            if tekst and src in punkty and src not in przyjete and tekst != punkty[src]:
                dobry, zle = sprawdz_tekst(src, tekst, punkty[src], m, o, k)
                if zle:
                    wypadlo[src] = {"tekst": tekst, "slowa": zle}
                if dobry:
                    przyjete[src] = dobry
                    odrzucone.pop(src, None)
                else:
                    odrzucone[src] = zle
        tresc = wmod.bez_podpisu(r.get("wiadomosc") or "", m)
        if tresc and not wiad:
            dobra, zle = sprawdz_tekst("wiadomosc", tresc, "", m, o, k)
            if zle:
                wypadlo["wiadomosc"] = {"tekst": tresc, "slowa": zle}
            if dobra:
                wiad = {"temat": czysc(r.get("temat"))[:150], "wiadomosc": wmod.zmiesc(wmod.z_dostepnoscia(dobra, jezyk) + "\n\n" + wmod.podpis(m, jezyk), maks)}
                odrzucone.pop("wiadomosc", None)
            else:
                odrzucone["wiadomosc"] = zle
        if "wiadomosc" not in odrzucone and odrzucone.get("podsumowanie", [_DLUGOSC]) == [_DLUGOSC]:
            break               # druga odpowiedź kosztuje, a resztę zastąpi tekst z Master CV
        uwagi = "\n\nPROGRAM ODRZUCIŁ TE FRAGMENTY, bo mają słowa bez pokrycia w Master CV:\n" + "\n".join(f"- {s}: {', '.join(z[:12])}" for s, z in odrzucone.items()) + \
                "\nNapisz odpowiedź jeszcze raz, bez tych słów i bez ich zamienników. Trzymaj się słów z punktów."
    for x in teksty(doc):
        x["tekst"] = przyjete.get(x["src"], x["tekst"])
    if wypadlo:
        doc["wypadlo"] = wypadlo            # do sprawdzenia, czy kontrola nie jest za ostra; do CV to nie trafia
    return doc, wiad, list(dict.fromkeys(z for x in wypadlo.values() for z in x["slowa"]))


def przenies(stary: dict[str, Any], doc: dict[str, Any], wiadomosc: str, o: Oferta, m: MasterCV) -> tuple[int, str]:
    """Przenosi z gotowego CV te teksty modelu, które przechodzą kontrolę. Zwraca ich liczbę i wiadomość albo pusty tekst."""
    k, bylo, ile = Kontrola(m), {x["src"]: x["tekst"] for x in teksty(stary)}, 0
    for x in teksty(doc):
        tekst = bylo.get(x["src"], "")
        if (x["src"] in m.po_id or x["src"] == "podsumowanie") and tekst and tekst != x["tekst"]:
            if dobry := sprawdz_tekst(x["src"], tekst, x["tekst"], m, o, k)[0]:
                x["tekst"], ile = dobry, ile + 1
    tresc = "" if wmod.z_szablonu(wiadomosc, m) else sprawdz_tekst("wiadomosc", wmod.bez_podpisu(wiadomosc, m), "", m, o, k)[0]
    calosc = wmod.zmiesc(wmod.z_dostepnoscia(tresc, doc["jezyk"]) + "\n\n" + wmod.podpis(m, doc["jezyk"]), wmod.limit(o.aplikuj.get("rodzaj", "")))
    return (ile + 1, calosc) if tresc else (ile, "")


# --- Wyróżnianie zmian ---
def wyroznij(tekst: str, wzor: str, m: MasterCV) -> str:
    """HTML z oznaczeniem: <mark> to słowa spoza Master CV, .zmienione to przeredagowane zdanie."""
    nowe = set(nowe_slowa(tekst, m))
    wyn, ost = [], 0
    for x in re.finditer(r"[\w.+#/-]+", tekst):
        s = x.group(0)
        if any(w in nowe for w in slowa(s)):
            wyn.append(html.escape(tekst[ost:x.start()]) + f"<mark>{html.escape(s)}</mark>")
            ost = x.end()
    wyn.append(html.escape(tekst[ost:]))
    kod = "".join(wyn).replace("</mark> <mark>", " ")
    if wzor and norm(tekst) != norm(wzor):
        return f'<span class="zmienione">{kod}</span>'
    return kod


def wzorzec(src: str, m: MasterCV, jezyk: str, kat: str) -> str:
    """Tekst z Master CV odpowiadający fragmentowi, do porównania."""
    if src == "podsumowanie":
        a = m.d["atuty"].get(_kategoria_cv(kat))
        return m.tekst(src, jezyk) + (" " + t(a, jezyk) if a else "")
    return m.tekst(src, jezyk)
