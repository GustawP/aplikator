"""Rozpoznaje, co mówi mail z rekrutacji. Decyduje pełna treść, nie sam temat.

Treść maili zostaje na Twoim komputerze: nie trafia do modelu językowego.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import html as _html

from bs4 import BeautifulSoup

from ..text import czysc, norm

ATS = re.compile(r"(erecruiter\.pl|successfactors\.(eu|com)|myworkday\.com|smartrecruiters\.com|elevato\.net|elementapp\.ai|darwinbox\.in|"
                 r"greenhouse(-mail)?\.io|lever\.co|teamtailor|recruitee\.com|traffit\.com|icims\.com|workable(mail)?\.com|ashbyhq\.com|jobvite|"
                 r"taleo\.net|oraclecloud\.com|bamboohr|personio|softgarden|hrlink|aplikacje\.pracuj\.pl|avature|cornerstone|jobs2web\.com)$")
ALERTY = re.compile(r"(jobnotification@|jti-jobnotifications@|opportunities@campaign\.inside-pmi\.com|rekomendacje@wysylka\.pracuj\.pl|"
                    r"jobalerts?-noreply@linkedin\.com|jobs-listings@linkedin\.com|alert\w*@.*(jooble|rocketjobs|justjoin|pracuj|olx|indeed|talentdays|absolvent))")
ZWIAZANE = re.compile(r"rekrut|aplikac|aplikuj|\bstaz|praktyk|\bcv\b|stanowisk|interview|applica|internship|\bposition\b|recruit|rozmow\w+ (kwal|rekr|tel|on)|"
                      r"zaproszeni|kandydat|candidate|zgloszeni|applying")

ODMOWA = re.compile("|".join([
    r"nie zosta\w+ (zakwalifikowan|wybran|rozpatrzon\w+ pozytywnie)", r"niestety[^.]{0,80}(nie mozemy|zdecydowalismy|nie zdecydowalismy|nie przejd|nie zaprosimy|wybralismy|kontynuowac)",
    r"(nie mozemy|nie bedziemy mogli) (teraz |obecnie |tym razem )?(zaprosic|zaproponowac|kontynuowac)", r"aktualnie nie mozemy", r"tym razem nie",
    r"zdecydowal\w* sie (na wspolprace|kontynuowac)[^.]{0,40}(z kims innym|innymi|inna osoba|innym kandydat)", r"wybralismy (inn|kandydat)",
    r"nie bedziemy kontynuowac", r"zakonczylismy (proces|rekrutacje)[^.]{0,80}(inn|wybral)", r"przedstawil\w+ sie lepiej|inni kandydaci|innych kandydatow",
    r"we regret to inform", r"we.?re sorry to (say|inform|tell)", r"(will|are) not (be )?(moving|proceeding|progress)", r"not to (move|proceed|progress)",
    r"unfortunately[^.]{0,120}(not|other|unable|decided)", r"(moved|move|moving|proceed|proceeding) forward with (other|another)",
    r"chosen to (move|proceed|continue) (forward )?with (other|another|candidates)", r"other candidates (whose|who)", r"not been (selected|successful|shortlisted)",
    r"(decided|chosen) to (pursue|proceed with|move forward with) other", r"position has been filled",
]))
DZIALANIE_MOCNE = re.compile("|".join([
    r"zapraszamy (cie|pana|pania|panstwa) (na|do) (rozmow|spotkan|kolejn|nastepn|drug|test|assessment|udzial)", r"(chcielibysmy|chcialbym|chcialabym|milo nam|pragniemy) (cie |pana |pania )?zaprosic",
    r"zaproszenie (na|do) (rozmow|spotkan|test|assessment|kolejn|drug)", r"(prosze|prosimy) o (wybor|wybranie|potwierdzenie|podanie|kontakt|odpowiedz|uzupelnienie|wypelnienie|przeslanie|wykonanie|rozwiazanie)",
    r"wybierz (dogodny )?termin", r"czy (moglbys|moglaby|mozemy)[^.]{0,60}(porozmawiac|rozmow|spotka|zadzwonic)", r"kiedy (moglibysmy|mozemy|bedzie)[^.]{0,40}(rozmow|zadzwonic)",
    r"we (would|.d) (like|love) to invite", r"(would like|pleased|happy) to invite you", r"you (are|have been) invited to", r"schedule (a|an|your) (call|interview|meeting)",
    r"(please )?(complete|take) (the|this|our|your) (\w+ ){0,3}(test|assessment|questionnaire|challenge|task)", r"next (step|stage) (is|will be|of)[^.]{0,60}(test|interview|assessment|call)",
    r"action required", r"zadanie rekrutacyjne", r"book (a|your) (slot|time|interview)",
]))
POTWIERDZENIE = re.compile("|".join([
    r"dziekujemy? za (zlozenie|przeslanie|wyslanie|zlozona|przeslana|twoja aplikac|twoje zgloszenie|zgloszenie|aplikowanie)",
    r"(dostalismy|otrzymalismy) (twoja |twoje |pana |pani )?(aplikac|zgloszeni|cv)", r"potwierdzamy (otrzymanie|przyjecie)", r"thank you for (applying|your application|submitting|sending)",
    r"application (successfully )?(submitted|received)", r"(have|has) (successfully )?rece\w+ your application", r"zgloszenie aplikacji",
]))
ZAKONCZONY = re.compile(r"zakonczyl zbieranie aplikacji|zakonczyl\w* (nabor|rekrutacj)|nabor (zostal )?(juz )?(zakonczon|zamkniet)|(proces rekrutacyjny|rekrutacja)[^.]{0,90}zosta\w+ (juz )?(zakonczon|zamkniet)")
KONTO = re.compile(r"one-time-pass|passcode|kod (weryfikac|jednorazow)|utworzenie konta|aktywowalismy twoje konto|successfully signed up|welcome to .{2,30} careers|"
                   r"your talent is in good company|reset (hasla|your password)|verify your (email|account)|potwierdz (adres|swoj)")


@dataclass
class Mail:
    id: str
    czas: str                       # ISO
    nadawca: str                    # sam adres
    nadawca_nazwa: str
    temat: str
    tekst: str = ""
    html: str = ""
    url: str = ""


@dataclass
class Rozpoznanie:
    klasa: str                      # status | alert | podsumowanie | konto | niejasny | inne
    status: str = ""
    firma: str = ""
    stanowisko: str = ""
    portal_id: str = ""
    linki: list[tuple[str, str]] = field(default_factory=list)
    poza_portalem: bool = False     # Pracuj.pl tylko przekierował na stronę firmy, więc nie wie, czy formularz został wysłany


def interesujacy(nadawca: str, temat: str, znane_domeny: set[str]) -> bool:
    """Na podstawie samych nagłówków: czy warto otworzyć treść."""
    d = nadawca.lower().rsplit("@", 1)[-1]
    return bool(ATS.search(d) or ALERTY.search(nadawca.lower()) or d in znane_domeny or ZWIAZANE.search(norm(temat)))


def tekst_maila(m: Mail) -> str:
    """Treść z zachowanymi wierszami, bez znaczników tabel i adresów obrazków."""
    if m.html:
        s = BeautifulSoup(m.html, "lxml")
        for t in s(["style", "script", "head", "title"]):
            t.decompose()
        surowy = s.get_text("\n")
    else:
        surowy = re.sub(r"\[([^\]]*)\]\(https?://[^)]*\)", r"\1", _html.unescape(m.tekst))
    wiersze = [czysc(w).strip(" |*") for w in surowy.split("\n")]
    return "\n".join(w for w in wiersze if re.search(r"\w", w))


def _linki(m: Mail) -> list[tuple[str, str]]:
    if m.html:
        return [(a["href"], czysc(a.get_text(" "))) for a in BeautifulSoup(m.html, "lxml").find_all("a", href=True)]
    wyn = [(u, t) for t, u in re.findall(r"\[([^\]]{3,200})\]\((https?://[^)\s]+)\)", m.tekst)]
    znane = {u for u, _ in wyn}
    return wyn + [(u, "") for u in re.findall(r"https?://[^\s)>\]\"']+", m.tekst) if u not in znane]


_STANOWISKO = [
    r"na stanowisk[ou]:?\s*[-–]?\s*[„\"“]?(.+?)[”\"]?(?=\s*(?:\.\s|\.$|!|\?|\n|$| za pośrednictwem| i czas | - REQ|, w ramach))",
    r"w ramach programu\s+(.+?)(?=[!.\n])",
    r"(?:for|to) the (?:position|role):?\s*(?:of |for )?[\"“]?(.+?)[”\"]?(?=\s*(?:\.\s|\.$|,|!| in Allfunds| with |\n|$| and ))",
    r"interest in the (.+?) (?:position|role)\b", r"applying for the (.+?) (?:position|role)\b", r"application for (.+?)(?=\s+at |\s*$)",
    r"join us as (?:a |an |the )?(.+?)(?=\s+\d{4,}|[.,\n]|$)", r"Your application\s*[–-]\s*(.+?)(?=\n|\s+Dear|$)",
    r"\| (.+)$",
]


def _wyciagnij_stanowisko(temat: str, tekst: str, firma: str) -> str:
    for zrodlo in (temat, tekst[:1800]):
        for w in _STANOWISKO:
            m = re.search(w, zrodlo, re.I)
            if not m:
                continue
            s = czysc(m.group(1)).strip(" .,-–:„”\"")
            s = re.sub(r"^(the )?following position:?\s*", "", s, flags=re.I)
            s = re.sub(r"^(PB_\w+|REQ-?\d+|\d{4,})\s+", "", s)
            s = re.sub(r"\s+(w|at|in)\s+" + re.escape(firma) + r"\W*$", "", s, flags=re.I) if firma else s
            # Adres biura doklejony do nazwy: „... (k/m) - Jutrzenki 105, 02-230 Warszawa, Poland”
            s = re.sub(r"\s+-\s+[^-]*\b(\d{2}-\d{3}|Warszawa|Warsaw)\b.*?(Poland|Polska)?$", "", s) if re.search(r"(Poland|Polska)$", s) else s
            if 3 < len(s) < 140 and not re.search(r"ringier|dziękuj|thank you", s, re.I):
                return s
    return ""


def _porzadna_firma(f: str) -> str:
    f = re.sub(r"\s+(recruitment|talent acquisition|hr|careers?|hiring) ?(team|department|dept)?$|^(dział personalny|hr)\s+", "", czysc(f), flags=re.I)
    f = re.sub(r"\bz oo\b", "z o.o.", f).strip(" ,:!-–")
    return f if re.search(r"(o\.o|S\.A|k)\.$", f) else f.rstrip(".") + ("." if re.search(r"(z o\.o|S\.A)$", f.rstrip(".")) else "")


def _firma_z_maila(m: Mail, tekst: str) -> str:
    """Nazwa firmy z tematu, treści albo nazwy nadawcy."""
    for w in (r"^Rekrutacja\s+(\S.{1,30}?)\s+na stanowisko", r"(?:aplikacji|aplikację|zgłoszenie|aplikacja|rekrutacji) do (?:firmy )?(.+?)(?=\s*(?:/|\s[-–]\s|$| na stanowisko))",
              r"złożenie aplikacji\s+([A-Z][A-Z &.]{4,40}?)\s*(?:/|$)", r"złożenie aplikacji\s*[-–]\s*(.+)$", r"^(.{3,60}?)\s*[-–]\s*(?:Dziękuj|Thank you|Informac|Information|Zgłoszenie|Podziękow|Your application)",
              r"applying to (.+?)(?=\s*(?:/|-|–|$))", r"procesie rekrutacyjnym w firmie (.+?)(?=\s*$)", r"interest in (?!the )(.+?)(?=\s*$)",
              r"\| ([A-Z].{3,50}?)\s*$", r"\bat ([A-Z].{2,40}?)(?=\s*$)", r"Application\s*[–-]\s*(.{2,40})$"):
        x = re.search(w, m.temat, re.I)
        if x and not re.search(r"stanowisk|position|recruitment|dziękuj|thank|internship|praktyki|staż", x.group(1), re.I):
            return _porzadna_firma(x.group(1))
    x = re.search(r"wysłany przez:\s*([^(\n]{3,60}?)\s*[(\n]", tekst)
    if x:
        return _porzadna_firma(x.group(1))
    x = re.search(r"Dziękujemy za aplikację\s*[-–]\s*(.+)", tekst)
    if x:
        return _porzadna_firma(x.group(1).split(" Treść")[0])
    d = m.nadawca.lower()
    for k, v in {"erstebp@": "Erste Bank Polska", "ing@myworkday": "ING", "jobimpulse@": "JobImpulse"}.items():
        if d.startswith(k):
            return v
    x = re.search(r"\b(?:at|w|do|with|joining) (JT International|JTI|BAT|PKO Banku? Polski\w*|PKO BP|Allfunds|Lionbridge)\b", tekst)
    if x:
        return {"JT International": "JTI", "PKO BP": "PKO Bank Polski"}.get(x.group(1), x.group(1))
    if "successfactors" in d and re.search(r"naszego banku|Departament (Sieci|Produktów|Bankowości)", tekst):
        return "PKO Bank Polski"
    if m.nadawca_nazwa and not re.search(r"no.?reply|donotreply|notification|^system|^careers?$|^rekrutac|erecruiter|smartrecruiters|workday|successfactors", m.nadawca_nazwa, re.I):
        return _porzadna_firma(m.nadawca_nazwa)
    dom = d.rsplit("@", 1)[-1]
    if not ATS.search(dom) and not re.search(r"gmail|outlook|wp\.pl|o2\.pl|onet|interia|yahoo", dom):
        return dom.split(".")[-2].capitalize() if "." in dom else dom
    return ""


def rozpoznaj(m: Mail) -> Rozpoznanie:
    nad, temat = m.nadawca.lower(), norm(m.temat)
    tekst = tekst_maila(m)
    n = norm(tekst)

    if ALERTY.search(nad):
        wz = r"(pracuj\.pl/praca/[^?#]*oferta,\d+|kariera\.pkobp\.pl/job/|jobs\.jti\.com/job/|pmicareers\.com/.*/job/|linkedin\.com/(comm/)?jobs/view/\d+|/job/[^/]+/\d+)"
        l = [(u, t) for u, t in _linki(m) if re.search(wz, u)]
        return Rozpoznanie("alert", linki=list(dict.fromkeys(l)))

    if nad.endswith("@aplikacje.pracuj.pl"):
        return _pracuj(m, temat, tekst, n)

    if KONTO.search(temat) or (KONTO.search(n[:400]) and not POTWIERDZENIE.search(temat)):
        return Rozpoznanie("konto")
    if not (ATS.search(nad.rsplit("@", 1)[-1]) or ZWIAZANE.search(temat) or ZWIAZANE.search(n[:1500])):
        return Rozpoznanie("inne")

    firma = _firma_z_maila(m, tekst)
    r = Rozpoznanie("status", firma=firma, stanowisko=_wyciagnij_stanowisko(m.temat, tekst, firma))
    # Kolejność jest ważna: odmowa ma często neutralny temat i zaczyna się od podziękowań
    if ODMOWA.search(n):
        r.status = "odmowa"
    elif ZAKONCZONY.search(n):
        r.status = "nabor_zamkniety"
    elif DZIALANIE_MOCNE.search(temat) or DZIALANIE_MOCNE.search(_bez_warunkow(n)):
        r.status = "wymaga_dzialania"
    elif POTWIERDZENIE.search(temat) or POTWIERDZENIE.search(n[:900]):
        r.status = "dostarczona"
    else:
        r.klasa = "niejasny"
    return r


def _bez_warunkow(n: str) -> str:
    """Usuwa zdania typu „jeśli Twoja aplikacja nas zainteresuje, zaprosimy Cię na rozmowę” i stopki RODO."""
    zdania = re.split(r"(?<=[.!?])\s+", n)
    return " ".join(z for z in zdania if not re.search(
        r"\b(jesli|jezeli|gdy|w przypadku|w razie|if|should|in case|wybranymi|wybrane osoby|selected candidates|shortlisted)\b|danych osobowych|personal data|unsubscribe|nie odpowiada\w* na", z))


def _pracuj(m: Mail, temat: str, tekst: str, n: str) -> Rozpoznanie:
    if "podsumowanie twoich aplikacji" in temat or "zobacz kompetencje pozostalych" in temat:
        return Rozpoznanie("podsumowanie")
    r = Rozpoznanie("status")
    s = re.match(r"^(.*):\s*(Twoja aplikacja|pracodawca)\b", m.temat)
    r.stanowisko = czysc(s.group(1)) if s else ""
    # Właściwa oferta jest w linku do Twoich aplikacji (oid) albo w linku z numerem Twojej aplikacji (aid).
    # Pozostałe linki to polecane oferty innych firm.
    wszystkie = _linki(m)
    for u, _ in wszystkie:
        x = re.search(r"[?&;]oid=(\d+)", u)
        if x and "moje-aplikacje" in u:
            r.portal_id = x.group(1)
            break
    if not r.portal_id:
        r.portal_id = next((x.group(1) for u, _ in wszystkie if re.search(r"[?&;]aid=\d+", u) for x in [re.search(r"oferta,(\d+)", u)] if x), "")
    f = re.search(r"pracodawca\s+(.+?)\s+(?:zakończył|zapoznał|otrzymał|zdecydował|zmienił|nie zdecydował|czeka|udziela|prosi|zadał|potrzebuje)", tekst) or re.search(r"logo firmy\s+(.+?)(?=\s{2,}|\n|$)", tekst)
    if f:
        r.firma = _porzadna_firma(f.group(1))
    elif r.portal_id:
        nazwy = [t for u, t in wszystkie if f"oferta,{r.portal_id}" in u and t and norm(t) != norm(r.stanowisko)]
        r.firma = _porzadna_firma(nazwy[0]) if nazwy else ""
    if "jest juz u pracodawcy" in temat or "aplikacja jest juz u pracodawcy" in n:
        r.status = "dostarczona"
    if "zapoznal sie z twoja aplikacja" in temat or "zapoznal sie z twoja aplikacja" in n:
        r.status = "obejrzana"
    if re.search(r"udziela bezposrednich informacji", temat):
        r.status, r.poza_portalem = "dostarczona", True
    if re.search(r"czeka na (dodatkowe )?(informacje|odpowiedz)|prosi (cie )?o|ma (do ciebie )?pytani|zaprasza", temat):
        r.status = "wymaga_dzialania"
    if re.search(r"nie zdecydowal sie na wspolprace|nie zostal\w* (wybran|zakwalifikowan)", temat):
        r.status = "odmowa"
    elif "zakonczyl rekrutacje" in temat or "zakonczyl" in n[:300]:
        if re.search(r"wspolprace z kims innym|z kims innym|wybral inn|zdecydowal sie na wspolprace|zakonczyl rekrutacje na stanowisko", n):
            r.status = "odmowa"
        else:
            r.status = "nabor_zamkniety"
    if not r.status:
        r.klasa = "niejasny"
    return r
