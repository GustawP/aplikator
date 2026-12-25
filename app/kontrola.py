"""Czy model językowy nie dopisał Ci czegoś, czego nie zrobiłeś.

Zasada: tekst od modelu może składać się tylko ze słów z Master CV i ze słów opisowych, które nie wnoszą nowego faktu.
W punkcie CV liczy się wyłącznie wpis, z którego ten punkt pochodzi, a w podsumowaniu i wiadomości każde zdanie musi
dać się wyjaśnić jednym wpisem. Dzięki temu doświadczenie z jednego projektu nie przechodzi do innego.
Zdanie, które się nie zgadza, wypada, a reszta zostaje.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .mastercv import MasterCV
from .text import norm, slowa, ten_sam_rdzen

# Zwykłe słowa pasują tylko w dokładnej formie: po samym początku „excel” byłby podobny do „except”
_ZWYKLE = frozenset(slowa(" ".join(x for x in Path(__file__).with_name("zwykle_slowa.txt").read_text(encoding="utf-8").splitlines() if not x.startswith("#"))))

# Mówią, jak o czymś napisać, a nie co zostało zrobione
_OPISOWE = frozenset(slowa("""
a i o w z na do od za po dla przy pod nad przez oraz lub albo ale jako jest są być się to ten ta te tego tej tym których który która które także też również m.in ze przed bez między
jak co gdzie kiedy już jeszcze więcej mój moje moja moim moich mam mogę mi ich ale więc bo dzięki jednocześnie równolegle ponadto dodatkowo obecnie poprzez wraz podczas według
praca pracy pracę pracuję pracowałem zespół zespole zespołu zespołowy projekt projektu projekcie projektach student studia studiów doświadczenie doświadczony umiejętność umiejętności znajomość znam
posiadam posiada praktyczny praktycznie praktyka praktykę łączę zajmuję zajmowałem zdobyte zdobyłem zdobywałem odpowiadam odpowiadałem odpowiedzialny ukierunkowany
wykorzystanie wykorzystuję wykorzystywałem wykorzystujący korzystam korzystając oparty oparciu opartego użyciu użycie ramach kątem etapach zadań zadania zadaniami zakres zakresu roli podstawie
realizacja realizowałem realizując realizowany implementacja implementowałem implementuję budowa budowie tworzyłem tworząc tworzenie tworzony stworzenie rozwijałem rozwijam rozwiązanie rozwiązań
prowadzenie prowadziłem prowadzony programistyczny akademicki analityczny techniczny informatyczny organizacyjny pozwala pozwoliła ułatwia pełny pełnym wymiarze dostępny dyspozycyjny dyspozycyjność
przeprowadzam przeprowadzałem przeprowadzanie przeprowadzenie przeprowadziłem działania działanie działaniem
podjęcia podejmuję podjąć skrupulatny skrupulatność rzetelny rzetelność dokładny dokładność precyzyjny precyzja terminowy terminowość dbam dbając dbałość dbałem solidny samodzielnie sprawnie
komunikacja współpraca współpracując formalny formalnie procedura procedury problem problemów rozwiązywanie rozwiązuję potrzeb kod kodu moduł bezpośredni dane danych danymi kilkuletni różny własny
posługuję zapewniam oferuję wspieram swobodnie aktywnie skutecznie regularnie poparty poparte zaplecze przygotowanie rozwinęło rozwinąłem rozwinięta wykształciło nauczyło dotyczący dotyczące takimi takich tam celu
studiuję studiując związany związane związanych chciałbym zależy dołączyć przydatny przyda zainteresowany możliwość rozmowa liczę dlatego właśnie szczególnie głównie np
koło kole koła naukowe naukowym później zaraz pełnego completed complete completing process
stała podstawy zrozumienie komunikatywność ukończyłem odbyłem natomiast godzin aplikacja aplikacji backend backendowy ml ci api apis dokumentacja dokumentacji arkusz arkusze arkuszach pakiet
system systemu systemów oprogramowanie narzędzie narzędzia środowisko środowisku program programy obszar poziom poziomie język języka stanowisko firma branża staż stażu
the an and or of to in for with on at by from as is are be was were my i we our this that these which also including during into using within through while well both across alongside after
work working experience experienced skills learning student team project projects day new good role roles position practical hands-on background familiar duties developed developing development created creating
building built designed implementing implemented featuring utilising leveraging via collaborated collaborating covering covers involving combines practices technical analytical
tasks accuracy solid strong strict structured careful reliable various several currently full-time available immediately additionally furthermore having set up clear office tools tool
like join opportunity discuss because relevant useful forward interested especially mainly can could
writing yours faithfully basis such previous used daily personal second hours pipeline pipelines suites providing provides provide ensuring handling handle effectively demonstrated documentation spreadsheets services framework
software system systems data code solutions workflow workflows environment environments english language level issue issues problem problems problem-solving
"""))

# Różne nazwy tego samego: słowo pasuje do wpisu, jeśli jest w nim inne słowo z tej samej grupy
_RODZINY = [frozenset(slowa(x)) for x in """
testy testów testowanie testuję testowałem testowania tests test testing tested testami testerskie sprawdzam sprawdzanie sprawdzałem
jira jirze jirę jirą
uczestników uczestnicy osób participants people
bieżących bieżące bieżącą codzienny codzienna codziennej codzienne day-to-day daily ongoing
wdrożenie wdrażanie wdrożyłem wdrażam wdrożony wdrażając wgrywam instaluję instalowanie instalowałem zainstalowałem instalacja installing installed installation rollout rolled deployed deploying deployment introducing introduced
poprawia poprawianie poprawiające korygowanie korekta koryguje korygującego corrects correcting correction
organizator organizacja organizuję organizowanie organizowałem zorganizowałem organiser organizer organising organizing organised organized organisation organization
transport logistyka logistyki logistykę logistyczny logistics
rozpatruje rozpatruję rozpatrywanie rozpatrywałem procedowanie proceduję procesowanie processing
porządkowanie porządkowałem uporządkowanie organising organizing organised organized
kieruję kierowanie kierowałem kierując przewodniczę przewodniczący koordynacja koordynuję koordynowanie koordynator coordinating coordination prowadzenie led leading lead chairing chair head heading leadership
weryfikacja weryfikuję weryfikowanie sprawdzanie sprawdzam reviewing review verifying verification verify checking
analiza analizuję analizowałem analizie analysing analysis analysed analyzing analytics
pomoc pomagam pomagałem wsparcie wspieram wspieranie wspierający help helping support supporting supported assisting assist assistance
przygotowanie przygotowywanie przygotowuję przygotowałem preparing prepared preparation prepare
użytkowniczka użytkowniczki użytkownik użytkowników użytkownika użytkownikami użytkownikiem user users end-user
plik pliki plików plikami plikach files file
cli terminal terminalowy terminalowym command-line konsola konsolowy wiersz poleceń
integracja integracji integrację integrowanie połączenie łączenie integrating integration integrated combining connecting connected
linux linuksa linuksie linuksem
ukrywające ukrywa ukrywanie hide hides hidden hiding
sklep sklepie sklepu store shop e-commerce
zarządzanie zarządzania zarządzać zarządza managing manages manage management
wysyłka wysyłkę wysyła wysyłam wysyłanie send sends sending sent
wystawianie wystawia wystawiam issuing issues issued
instrukcja instrukcję instrukcje instructions instruction guide
sale salami sal salom rooms room
liczba liczbę statystyki statistics
nakładających kolizja kolizji konflikt konfliktów overlapping overlaps conflict conflicts collisions detection wykrywanie detecting
automatycznie automatyczne automatyczny automatyzacja automatyzacji automatyzujący zautomatyzowane automated automating automatically automation
błędów błędy bugs bug errors error defects
ujawniła pokazało pokazały showed shown exposed wykrycie wykryła wykryć wykryłem wykryły wyłapały niewykryte niewyłapane pominięte revealed missed identified identifying identify catching uncovering found
rachunkowy rachunkowym rachunkowego księgowy księgowe księgowych księgowej rachunkowo-księgowe accounting
wywiady wywiadów interviews interview badanie research
prototyp prototypu prototypowanie prototype prototyping
plan planu planowanie harmonogram planning
strojenie dostrajanie tuning tune tuned hyperparameter hiperparametrów trenuję trenowanie trenowałem train trained training uczenie
klasyfikacja classification drzewa trees knn svc
modele modeli modelowanie models modelling modeling model
dokumenty dokumentów dokumentacja dokumentacji documents documentation document
rezerwacje rezerwacjami rezerwacji bookings booking
walidacja walidację validation validating validate
decyzje decyzji decisions decision decyzyjny
regulamin regulaminem regulaminy regulaminów regulaminami przepisy regulations rules guidelines compliance
wnioski wniosków applications application
subskrypcje subskrypcji subskrypcjami subscriptions subscription
zadania eksperymenty eksperymentów experiments experiment tracking tracked track logged log logging śledzenie zapisem zapisuję
e-faktur e-faktury faktur faktury fakturowanie e-invoices e-invoicing invoices invoice invoicing electronic
wydarzenia wydarzeń events event wyjazdy wyjazdów trips
studenckie studencki studentów studentom studenta students
interfejs interfejsem interface ui graficzny
baza bazy baz bazami databases database relational relacyjne
sztuczna sztucznej inteligencja inteligencji ai generatywna generative openai langchain
regresja logistyczna regression logistic
""".strip().splitlines()]

_ANGIELSKI = re.compile(r"\b(?:biegl\w*|plynn\w*|fluen\w*|proficien\w*)\b")
_NIEMIECKI = re.compile(r"\b(?:biegl\w*|plynn\w*|fluen\w*|proficien\w*)\W+(?:\w+\W+){0,3}(?:niemieck\w*|german)\b")
_CERTYFIKAT = re.compile(r"\b(?:certyfik\w*|certif\w*)\b")
_DOKUMENTACJA = re.compile(r"\b(?:dokumentacj\w* techniczn\w*|techniczn\w* dokumentacj\w*|technical documentation)\b")
_LATA = re.compile(r"\b(?:[1-9]\d?|two|three|four|five|six|seven|eight|nine|ten|dwa|dwoch|trzy|trzech|cztery|czterech|piec|pieciu|szesc|dziesiec)\s*\+?\s*(?:years?|lat|lata|latami|letni\w*)\b")
_KONIEC_ZDANIA = re.compile(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„\"])")
_ZDANIA = re.compile(r"(?<=[.!?;])\s+|,\s+(?:a|and|while|natomiast)\s+|\s+and\s+(?=(?:led|later|at|in|during)\s)|\s+[–-]\s+|\n+")


@lru_cache(maxsize=8192)
def _rodziny(x: str) -> tuple[int, ...]:
    return tuple(i for i, r in enumerate(_RODZINY) if x in r or any(ten_sam_rdzen(x, y) for y in r))


def _zbior(tekst: str) -> frozenset[str]:
    """Słowa razem z częściami nazw złożonych: „JPK_FA” to także „JPK”, a „ASP.NET” to także „.NET”."""
    w = set(slowa(tekst))
    w |= {c for x in w for c in re.split(r"[_/.-]", x) if len(c) > 2} | ({".net"} if "asp.net" in w else set())
    return frozenset(w)


def _jest(x: str, zbior: frozenset[str]) -> bool:
    if x in zbior or any(ten_sam_rdzen(x, y) for y in zbior):
        return True
    moje = set(_rodziny(x))
    return bool(moje) and any(moje & set(_rodziny(y)) for y in zbior)


class Kontrola:
    def __init__(self, m: MasterCV):
        self.m, d = m, m.d
        zb = lambda x: _zbior(" ".join(m._wszystkie_teksty(x)))
        # Prawdziwe w każdym zdaniu: kim jesteś, co studiujesz, jakie znasz narzędzia i języki
        self.wspolne = zb([d["osoba"], d["podsumowanie"], d["wyksztalcenie"], d["umiejetnosci"]]) | frozenset(slowa(" ".join(m.znane))) | _OPISOWE
        self.wpisy = {w["id"]: zb(w) for w in d["doswiadczenie"] + d["projekty"]}
        self.punkty = {w["id"]: zb(w) for w in d["ze_studiow"] + d["organizacyjne"]}
        # atuty łączą dwa miejsca w jednym zdaniu, więc liczą się osobno po przecinku
        atuty = [_zbior(c) for g in ("atuty", "atuty_drugie") for a in (d.get(g) or {}).values() for t in a.values() for c in _ZDANIA.split(t)]
        self.zrodla = [*self.wpisy.values(), *self.punkty.values(), *atuty, zb(d["kursy"])]
        self.studia = zb([d["wyksztalcenie"], d["osoba"]])
        # Zdanie o danym miejscu („rozpoznaj” w Master CV) może mówić tylko o tym, co jest w tym wpisie. Mówią o nim też zdania z podsumowania i atutów
        self.wzory = {w["id"]: re.compile(w["rozpoznaj"]) for w in d["doswiadczenie"] + d["projekty"] if w.get("rozpoznaj")}
        zdania = [c for a in [*(a for g in ("atuty", "atuty_drugie") for a in (d.get(g) or {}).values()), d["podsumowanie"]] for x in a.values() for c in _ZDANIA.split(x)]
        self.miejsca = {n: frozenset().union(self.wpisy[n], *(_zbior(c) for c in zdania if wz.search(norm(c)))) for n, wz in self.wzory.items()}

    def punkt(self, src: str, tekst: str) -> list[str]:
        """Słowa w punkcie CV, których nie tłumaczy wpis, z którego ten punkt pochodzi."""
        swoje = self.wpisy.get(src.split(".")[0]) or self.punkty.get(src) or frozenset()
        return self._bez_pokrycia(tekst, swoje | _OPISOWE) + self._przesada(tekst)

    def tekst(self, tekst: str, dozwolone: str = "") -> list[str]:
        """Słowa w podsumowaniu albo wiadomości, których w danym zdaniu nie tłumaczy żaden wpis Master CV."""
        inne, zle = frozenset(slowa(dozwolone)), []
        wolne = self.wspolne | inne
        for zdanie in _ZDANIA.split(tekst):
            if miejsca := [n for n, wz in self.wzory.items() if wz.search(norm(zdanie))]:
                zle += self._bez_pokrycia(zdanie, frozenset().union(_OPISOWE, inne, self.studia, *(self.miejsca[n] for n in miejsca)))
                continue
            reszta = self._bez_pokrycia(zdanie, wolne)
            if reszta:
                zle += min((self._bez_pokrycia(" ".join(reszta), z) for z in self.zrodla), key=len)
        return list(dict.fromkeys(zle + self._przesada(tekst)))

    def bez_zmyslen(self, tekst: str, dozwolone: str = "", dodatkowo=lambda zdanie: []) -> tuple[str, list[str]]:
        """Tekst bez zdań, które mówią więcej niż Master CV, i słowa, przez które wypadły."""
        akapity, zle = [], []
        for akapit in tekst.split("\n"):
            zostaje = []
            for zdanie in _KONIEC_ZDANIA.split(akapit):
                x = self.tekst(zdanie, dozwolone) + dodatkowo(zdanie)
                zle += x
                if not x:
                    zostaje.append(zdanie)
            if zostaje or not akapit:
                akapity.append(" ".join(zostaje))
        return re.sub(r"\n{3,}", "\n\n", "\n".join(akapity)).strip(), list(dict.fromkeys(zle))

    @staticmethod
    def _bez_pokrycia(tekst: str, zbior: frozenset[str]) -> list[str]:
        return [x for x in dict.fromkeys(slowa(tekst)) if len(x) > 1 and x not in _ZWYKLE and not _ANGIELSKI.fullmatch(x) and not _jest(x, zbior)]

    @staticmethod
    def _przesada(tekst: str) -> list[str]:
        """„Biegle” tylko o angielskim, a certyfikat tylko przy kursie Dataiku, do którego się przygotowałeś."""
        zle = []
        for zdanie in re.split(r"(?<=[.!?;])\s+|\n+", norm(tekst)):
            if (x := _ANGIELSKI.search(zdanie)) and not re.search(r"angielsk|english", zdanie[max(0, x.start() - 45):x.end() + 45]):
                zle.append(x.group(0))
            if x := _NIEMIECKI.search(zdanie):
                zle.append(x.group(0))
            if (x := _CERTYFIKAT.search(zdanie)) and "dataiku" not in zdanie:
                zle.append(x.group(0))
            if x := _LATA.search(zdanie):               # lata doświadczenia podaje tylko Master CV
                zle.append(x.group(0))
            if x := _DOKUMENTACJA.search(zdanie):       # instrukcja dla użytkowniczki to nie dokumentacja techniczna
                zle.append(x.group(0))
        return zle
