"""Szybki filtr regułami: umowa, miejsce, branża, język. Liczy też punkty dopasowania."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .config import Config
from .oferta import Oferta
from .text import czysc, jezyk, norm, skroc

STAZ = re.compile(r"\b(staz\w*|praktyk(?:a|i|ant\w*)?|praktykant\w*|intern(?:ship)?s?|trainee\w*|stazyst\w*|apprentice\w*|working student|summer analyst|"
                  r"program stazowy|stazowy)\b")

KATEGORIE: dict[str, tuple[str, str, str]] = {
    # klucz: (nazwa, wzorzec w tytule, wzorzec w treści); kolejność = pierwszeństwo przy tytule
    "helpdesk": ("Wsparcie IT", r"help\s?-?desk|service\s?desk|\bit support|technical support|desktop support|(wsparci\w*|support\w*)\s.{0,18}\b(it|its|informat\w*|techn\w*|uzytkownik\w*)\b|"
                                r"\binformatyk\b(?! danych)|administrator\w*.{0,14}\b(it|system\w*|sieci)\b|\bit specialist|systemy microsoft|sysadmin",
                 r"help\s?desk|service desk|active directory|wsparci\w+ (techniczn|uzytkownik)|microsoft 365|obslug\w+ zgloszen|ticket"),
    "ml": ("Data Science i AI", r"machine learning|\bml\b|\bai\b|sztuczn\w+ inteligenc|data scien|\bnlp\b|\bllm\b",
           r"machine learning|uczeni\w+ maszynow|\bai\b|\bllm|pytorch|tensorflow|scikit"),
    "qa": ("Testowanie", r"\bqa\b|\btester|testow|quality assurance|test engineer|playtester|software test",
           r"scenariusz\w* testow|test\w* (manualn|automatyczn|regresyjn|akceptacyjn)|test cases|quality assurance"),
    "backend": ("Programowanie", r"\.net|\bc#|\bpython|back-?end|software (engineer|develop)|programist|developer|\bjava\b|fullstack|full stack|integration engineer",
                r"\bpython|\bc#|\.net|\bjava\b|rest api|backend|\bgit\b"),
    "dane": ("Dane i BI", r"\bdata\b(?! cent)|danych|power ?bi|\bbi\b|business intelligence|raportow|reporting|statistic|hurtowni|analityk\w*|analytic\w*|biostat",
             r"power ?bi|\bsql\b|tableau|analiz\w+ danych|data analy|raport\w*|excel|statistic|\betl\b"),
    "it": ("IT", r"\bit\b|informat\w*|devops|cloud|cyber\w*|\bsap\b|\berp\b|system\w*|application consultant|solution architect|cyfryzac|infrastructure|\btech\b",
           r"devops|cloud|azure|aws|\bsap\b|infrastruktur|automatyzacj"),
    "finanse": ("Finanse i księgowość", r"finans\w*|financial|controlling|kontroling\w*|ksiegow\w*|accountant|accounting|accounts (payable|receivable)|audyt\w*|audit\w*|ryzyk\w*|\brisk|treasury|skarb\w*|podatk\w*|\btax\b|faktoring\w*|credit",
                r"ksiegow|faktur|finansow|controlling|sprawozda|excel"),
    "analizy": ("Analizy", r"analiz\w*|analyst\w*|analysis|business consulting|consulting", r"analiz\w+|analyz|analys"),
    "inne": ("Inne staże", r"(?!)", r"(?!)"),       # staż, którego branży nie udało się rozpoznać
    "administracja": ("Administracja", r"administrac\w*|\bbiur[aoeuz]\w*|office|\bkadr\w*|dokument\w*|back office|personaln\w*|asystent\w*", r"dokumentacj|administracyjn|obieg dokument|korespondencj"),
}

# Branża nadana przez portal, gdy tytuł i treść jej nie zdradzają
_Z_PORTALU = [
    ("helpdesk", r"helpdesk|wsparcie techniczne|technical support|^support$"),
    ("dane", r"baz(?:ami|y) danych|database|\bbi\b|big data|^(analytics|data)$|hurtowni"),
    ("ml", r"^ai$|data science|machine learning"),
    ("qa", r"testowanie|testing"),
    ("backend", r"rozwoj oprogramowania|software development|^(javascript|html|php|ruby|python|java|net|scala|c|mobile|go|game)$"),
    ("it", r"\bit\b|^(admin|devops|erp|security|architecture|other)$"),
    ("finanse", r"finans|finance|ksiegow|bookkeep|bankowosc|banking|controlling|kontroling|audyt|audit"),
    ("analizy", r"analiz|analysis|konsulting|consulting"),
    ("administracja", r"administracja biurowa|office administration|praca-biurowa"),
]

# Zdanie wymagające statusu studenta i słowa, które mówią, że nie jest on konieczny
_STATUS = re.compile(r"status\w{0,3} (?:\w+ )?(?:student|ucznia|uczni)|student status|(?:active|current|enrolled) student|working student|currently (?:enrolled|studying)|"
                     r"(?:jestes|musisz byc|szukamy|tylko dla) (?:\w+ ){0,2}student")
_NIE_TYLKO = re.compile(r"absolwen|graduate|alumn|lub osob|mile widzian|nice to have|dodatkowym atutem|nie (?:jest )?wymag|not required")

POZA_BRANZA = re.compile(
    r"sprzeda\w*|\bsales\b|handl\w*|marketing\w*|social media|\bbrand\b|\bpr\b|rekrut\w*|recruit\w*|\bhr\b|human resources|prawn\w*|prawo|\blegal\b|protokolant|"
    r"kierowc\w*|magazyn\w*|kurier\w*|(?:biur\w*|dzia\w*|pracownik\w*|straz\w*) ochrony|sprzedawc\w*|promotor\w*|fundrais\w*|grafi\w*|graphic|\bux\b|\bui\b|logist\w*|lancuch\w*|supply chain|"
    r"zakup\w*|procurement|vendor|produkcj\w*|elektronik\w*|mechani\w*|budowl\w*|budow\w*|lotnicz\w*|medyc\w*|klinicz\w*|leczniczych|farmac\w*|gastro\w*|"
    r"sprzat\w*|porzadk\w*|media\b|wideo|\bvideo|content|event\w*|customer service|obslug\w* klient\w*|call center|serwis\w*|samochod\w*|\boze\b|"
    r"energy|windykac\w*|fotograf\w*|kuchar\w*|kelner\w*|barista|opiekun\w*|nauczyciel\w*|translator|interpreter|receptionist|recepcjoni\w*")

WYSOKI = re.compile(r"\b(senior|starsz\w+|lead(er)?|principal|manager|menedzer\w*|kierowni\w*|dyrektor\w*|director|head|ekspert\w*|expert|"
                    r"architekt|architect|mid|regular|vp|chief|sr\.?)\b")

OBCE_JEZYKI = {
    "francuski": r"francusk\w*|french", "hiszpański": r"hiszpansk\w*|spanish", "włoski": r"wlosk\w*|italian", "szwedzki": r"szwedzk\w*|swedish",
    "niderlandzki": r"niderlandzk\w*|holendersk\w*|dutch", "czeski": r"czesk\w*|\bczech\b", "węgierski": r"wegiersk\w*|hungarian",
    "norweski": r"norwesk\w*|norwegian", "duński": r"dunsk\w*|danish", "fiński": r"finsk\w*|finnish", "portugalski": r"portugalsk\w*|portuguese",
    "rosyjski": r"rosyjsk\w*|russian", "ukraiński": r"ukrainsk\w*|ukrainian", "turecki": r"tureck\w*|turkish", "japoński": r"japonsk\w*|japanese",
    "chiński": r"chinsk\w*|chinese|mandarin", "koreański": r"koreansk\w*|korean", "arabski": r"arabsk\w*|arabic", "hebrajski": r"hebrajsk\w*|hebrew",
}


@dataclass
class Wynik:
    przeszla: bool
    powod: str = ""
    kategoria: str = ""
    priorytet: int = 0
    punkty: int = 0
    za: list[str] = field(default_factory=list)
    ryzyka: list[str] = field(default_factory=list)


def _data(iso: str) -> date | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")[:32]).date() if iso else None
    except ValueError:
        m = re.match(r"\d{4}-\d{2}-\d{2}", iso)
        return date.fromisoformat(m.group(0)) if m else None


def czy_staz(o: Oferta) -> bool:
    return bool(STAZ.search(norm(o.tytul)) or any(STAZ.search(norm(x)) for x in o.poziom + o.umowa))


def staz_na_pewno(o: Oferta) -> bool:
    """Staż w tytule albo w umowie. Sam poziom „praktykant / stażysta” na portalu miewają też oferty dla magazynierów."""
    return any(STAZ.search(norm(x)) for x in [o.tytul, *o.umowa])


def kategoria_z_portalu(o: Oferta) -> str:
    k = norm(o.kategoria_portalu)
    return next((nazwa for nazwa, wz in _Z_PORTALU if k and re.search(wz, k)), "")


def wymaga_studenta(o: Oferta) -> str:
    """Zdanie, w którym ogłoszenie wymaga statusu studenta. Puste, gdy przyjmuje też absolwentów albo to tylko atut."""
    atuty = {norm(x) for x in o.sekcje.get("mile_widziane", [])}
    if re.search(r"working student|\(student", norm(o.tytul)):
        return o.tytul
    for linia in [*o.sekcje.get("wymaga", []), *o.tresc.split("\n")]:
        linia = czysc(linia).lstrip("•- ")
        if norm(linia) in atuty:
            continue
        for zdanie in re.split(r"(?<!min\.)(?<!np\.)(?<!ok\.)(?<=[.;!?])\s+", linia):
            n = norm(zdanie)
            if _STATUS.search(n) and not _NIE_TYLKO.search(n):
                return skroc(zdanie, 160)
    return ""


def rozpoznaj_kategorie(o: Oferta) -> tuple[str, bool]:
    """Zwraca (kategoria, czy_z_tytulu)."""
    t = norm(o.tytul)
    for k, (_, w_tytule, _) in KATEGORIE.items():
        if re.search(w_tytule, t):
            # "analityk"/"analiza" bez słowa o danych to analizy, nie BI
            if k == "dane" and re.search(r"analityk|analytic", t) and not re.search(r"\bdata\b|danych|\bbi\b|statist|raport|report", t) \
                    and not re.search(KATEGORIE["dane"][2], norm(o.tresc or o.skrot)):
                continue
            return k, True
    tresc = norm(" ".join([o.skrot, *o.sekcje.get("oczekuje", []), *o.sekcje.get("wymaga", [])]) or o.tresc)
    naj, ile = "", 0
    for k, (_, _, w_tresci) in KATEGORIE.items():
        n = len(set(m.group(0) for m in re.finditer(w_tresci, tresc)))
        if n > ile:
            naj, ile = k, n
    return (naj, False) if ile >= 2 else ("", False)


def _umowa_w_tekscie(tekst: str) -> str:
    t = norm(tekst)
    if re.search(r"umow\w{0,3} zleceni\w*|umow\w{0,3}[- ]zleceni|mandate contract|contract of mandate|civil contract|zlecenie\b", t):
        return "zlecenie"
    if re.search(r"umow\w{0,3} (o )?(staz|praktyk)|internship (agreement|contract)", t):
        return "staz"
    return ""


def ocen(o: Oferta, cfg: Config, dzis: date | None = None) -> Wynik:
    dzis = dzis or date.today()
    f = cfg.get("filtry", {}) or {}
    t = norm(o.tytul)
    caly = "\n".join([o.tytul, o.skrot, o.tresc, *sum((o.sekcje.get(k, []) for k in o.sekcje), [])])
    ntresc = norm(caly)

    for s in f.get("wyklucz_w_tytule") or []:
        if norm(s) in t:
            return Wynik(False, f"Twoje słowo wykluczające w tytule: {s}")
    wymuszona = any(norm(s) in t for s in f.get("zawsze_przepusc") or [])

    # 1. Aktualność
    if o.zakonczona:
        return Wynik(False, "Nabór już zakończony")
    wygasa = _data(o.wygasa)
    if wygasa and wygasa < dzis:
        return Wynik(False, f"Ogłoszenie wygasło {wygasa:%d.%m.%Y}")
    opubl = _data(o.opublikowano)
    maks = int(cfg.get("szukanie.maks_wiek_dni", 60))
    if opubl and not wygasa and (dzis - opubl).days > maks:
        return Wynik(False, f"Ogłoszenie ma ponad {maks} dni")

    # 2. Miejsce
    miasta = [norm(m) for m in f.get("miasta") or ["Warszawa"]]
    miejsce = norm(o.lokalizacja)
    zdalna = o.zdalna or bool(re.search(r"praca zdalna|\bzdaln\w+|100% remote|fully remote|\bremote\b", norm(o.tryb + " " + o.lokalizacja)))
    w_miescie = any(m in miejsce for m in miasta)
    if not w_miescie and not (zdalna and f.get("zdalnie", True)):
        if miejsce:
            return Wynik(False, f"Poza Warszawą: {o.lokalizacja}")
        if o.ma_szczegoly and not any(m in ntresc for m in miasta):
            return Wynik(False, "Ogłoszenie nie podaje Warszawy ani pracy zdalnej")

    # 3. Język ogłoszenia
    jez = o.jezyk or (jezyk(caly) if len(caly) > 200 else "")
    if jez and jez not in (f.get("jezyki_ogloszen") or ["pl", "en"]):
        return Wynik(False, "Ogłoszenie nie jest po polsku ani po angielsku")

    # 4. Umowa
    staz = czy_staz(o)
    umowy = norm(" / ".join(o.umowa))
    zlecenie = "zleceni" in umowy or "mandat" in umowy
    if not staz and WYSOKI.search(t):
        return Wynik(False, f"Stanowisko dla osób z większym doświadczeniem: „{WYSOKI.search(t).group(0)}” w tytule")
    if staz and re.search(r"\b(manager|director|head of|kierowni\w+)\b", t) and not STAZ.search(t):
        return Wynik(False, "Stanowisko kierownicze oznaczone na portalu jako staż")
    if not staz and not zlecenie:
        z_tresci = _umowa_w_tekscie(caly) if not umowy else ""
        if umowy:
            return Wynik(False, f"Umowa: {' / '.join(o.umowa).lower()}, bez stażu i zlecenia")
        if not z_tresci and o.ma_szczegoly:
            return Wynik(False, "Nie jest to staż ani praktyki, a ogłoszenie nie podaje umowy zlecenia")
    poziomy = norm(" ".join(o.poziom))
    if not staz and poziomy and re.search(r"senior|ekspert|kierownik|menedzer|dyrektor|\bmid\b", poziomy) and not re.search(r"junior|asystent|mlodsz", poziomy):
        return Wynik(False, f"Poziom stanowiska: {', '.join(o.poziom).lower()}")

    # 5. Wymagania, których nie da się obejść
    if re.search(r"\bphd\b|doktoran\w*", t) and not re.search(r"master|\bmsc\b|bachelor|\bbsc\b|magist|student", t):
        return Wynik(False, "Staż tylko dla doktorantów")
    for nazwa, wz in OBCE_JEZYKI.items():
        if re.search(rf"(with|z jezykiem|z j\.?|jezyk|speak\w*|speaker\w*|[/(-]|and)\s*(?:{wz})|(?:{wz})[ -]*(speak\w*|language)", t):
            return Wynik(False, f"Wymagany język: {nazwa}")

    # 6. Branża
    kat, z_tytulu = rozpoznaj_kategorie(o)
    z_portalu = False
    p1 = f.get("priorytet_1") or []
    p2 = f.get("priorytet_2") or []
    obca = POZA_BRANZA.search(t)
    if wymuszona and not kat:
        kat = "it"
    if not wymuszona:
        if obca and (not z_tytulu or kat not in p1 or (kat == "it" and not re.search(r"\bit\b|informat", t))):
            return Wynik(False, f"Poza Twoimi branżami: „{obca.group(0)}” w tytule")
        if not staz and re.search(r"sprzeda\w*|\bsales\b|handlow\w*|marketing\w*|rekrut\w*|recruit\w*|call center", t):
            return Wynik(False, "Zlecenie w sprzedaży, marketingu albo rekrutacji")
        if kat == "it" and not staz and o.ma_szczegoly and not re.search(r"\bit\b|informat|devops|cloud|cyber|\bsap\b|\berp\b|tech\b", t) \
                and not re.search(r"\bit\b|informatyczn|oprogramowan|software|linux|windows|serwer|server|\bsieci\b|network", ntresc):
            return Wynik(False, "Nie rozpoznano IT: „system” w tytule, ale obowiązki są inne")
        if not kat:
            if staz and not o.ma_szczegoly:
                return Wynik(True, kategoria="", priorytet=2, punkty=0)     # oceni pełna treść
            if not staz_na_pewno(o):
                return Wynik(False, "Nie rozpoznano IT, danych, analiz, finansów ani administracji")
            kat, z_portalu = kategoria_z_portalu(o), True
            if kat not in p1 and kat not in p2:
                kat = "inne"
        if kat == "inne" and not f.get("inne_staze", True):
            return Wynik(False, "Staż z innej branży niż IT, dane, analizy, finanse i administracja")
        if kat != "inne" and kat not in p1 and kat not in p2:
            return Wynik(False, f"Branża wyłączona w ustawieniach: {KATEGORIE[kat][0]}")
        if kat not in p1 and not staz and f.get("priorytet_2_tylko_staz", True):
            return Wynik(False, f"{KATEGORIE[kat][0]}: to nie jest staż ani praktyki")
    prio = 3 if kat == "inne" else 1 if kat in p1 and not z_portalu else 2

    w = Wynik(True, kategoria=kat, priorytet=prio)
    _punkty(w, o, staz, zlecenie, z_tytulu, ntresc, caly)
    _status_studenta(w, o, koniec_studiow(cfg), dzis)
    return w


def koniec_studiow(cfg: Config) -> date:
    d = cfg.get("filtry.student_do")
    return d if isinstance(d, date) else (_data(str(d)) if d else None) or date(2027, 2, 28)


def _status_studenta(w: Wynik, o: Oferta, do: date, dzis: date) -> None:
    zdanie = wymaga_studenta(o)
    if not zdanie:
        o.fakty.pop("student", None)
        return
    o.fakty["student"] = zdanie
    if dzis <= do:
        w.punkty = min(99, w.punkty + 4)
    else:
        w.punkty = max(1, w.punkty - 25)
        w.ryzyka.append(f"wymaga statusu studenta: „{zdanie}”")


def _punkty(w: Wynik, o: Oferta, staz: bool, zlecenie: bool, z_tytulu: bool, ntresc: str, caly: str) -> None:
    p = {1: 58, 2: 42}.get(w.priorytet, 30)
    if w.kategoria == "inne":
        w.ryzyka.append("nie rozpoznałem branży, sprawdź opis")
    if z_tytulu:
        p += 6
    if staz:
        p += 8
        w.za.append("staż lub praktyki")
    if zlecenie or "zleceni" in ntresc:
        p += 3
    if o.stawka or re.search(r"platn\w+ staz|paid internship|wynagrodzeni|\d+ ?(zl|pln)", ntresc):
        p += 7
        w.za.append("płatne")
    if re.search(r"bez doswiadczenia|nie wymagamy doswiadczenia|wszystkiego (cie )?nauczymy|no experience|reszty cie nauczymy|pierwsz\w+ krok|podstawow\w+ (znajomosc|wiedz)", ntresc):
        p += 6
        w.za.append("nie wymaga dużego doświadczenia")
    if o.fakty.get("po_stazu") or re.search(r"mozliwosc\w* (stalego )?(zatrudnienia|pozostania|dalszej)|zostaje z nami", ntresc):
        p += 5
        w.za.append("możliwość zostania w firmie")
    if o.fakty.get("praktyki_studenckie"):
        p += 4
        w.za.append("można zaliczyć praktyki")
    if o.zdalna:
        p += 2
        w.za.append("praca zdalna")

    wymagania = norm(" . ".join(o.sekcje.get("wymaga", []))) or ntresc
    m = re.search(r"\b(\d{1,2})\s*(?:\+|-|–|do|to)?\s*\d*\+?\s*(?:lat|lata|years?)\b[^.\n]{0,40}(?:doswiadczen|experience)|(?:doswiadczen|experience)\w*[^.\n]{0,30}?\b(\d{1,2})\s*\+?\s*(?:lat|lata|years?)", wymagania)
    ile = int(m.group(1) or m.group(2)) if m else 0
    if 2 <= ile <= 10:
        p -= 18
        w.ryzyka.append(f"wymagane doświadczenie: od {ile} lat")
    if re.search(r"(?:graduat\w+|ukonczeni\w+ studiow)[^.\n]{0,60}(202[7-9]|2030)", ntresc):
        g = re.search(r"(?:graduat\w+|ukonczeni\w+ studiow)[^.\n]{0,60}?((?:december|june|july|may|september|lipiec|czerwiec|grudzien)?\s*(?:2028|2029|2030))|graduat\w+[^.\n]{0,30}(december 2027)", ntresc)
        if g:
            p -= 20
            w.ryzyka.append(f"szukają osób, które kończą studia później niż Ty: „{g.group(0).strip()}”")
    if re.search(r"master.?s (degree|students?)|studi\w+ magistersk\w+|\bmsc\b", ntresc) and re.search(r"designed for master|only master|\bmsc\b\)?$|studi\w+ magisterski", norm(o.tytul) + " " + ntresc[:1500]):
        p -= 14
        w.ryzyka.append("adresowane do studentów studiów magisterskich")
    m = re.search(r"[^.\n•]{0,45}(?:niemieck\w*|\bgerman\b)[^.\n•]{0,45}", caly, re.I)
    if m and not re.search(r"german (company|group|market|bank)", m.group(0), re.I):
        p -= 10
        w.ryzyka.append(f"niemiecki w ogłoszeniu (masz B1): „{m.group(0).strip()}”")
    for nazwa, wz in OBCE_JEZYKI.items():
        g = re.search(rf"(?:{wz})[^.\n]{{0,30}}\b(b1|b2|c1|c2|bieg\w*|plynn\w*|fluent|komunikatywn\w*)", ntresc)
        if g:
            p -= 25
            w.ryzyka.append(f"wymaga języka: {nazwa}")
            break
    if o.zrodlo == "olx":
        p -= 6
    w.punkty = max(1, min(99, p))
