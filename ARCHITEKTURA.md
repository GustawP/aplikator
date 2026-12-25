# Architektura

## Przepływ danych

1. `pipeline.szukaj()` przechodzi po źródłach z `app/sources/`. Awaria jednego nie zatrzymuje pozostałych.
2. Znany adres albo ta sama oferta: nie wraca na listę, dopisuje się tylko link. Tę samą ofertę poznaje po firmie, stanowisku i mieście, a przy innej nazwie firmy po stanowisku i wspólnej treści (`oferta.to_samo_ogloszenie`).
3. `filtry.ocen()`: umowa, miejsce, branża, język, aktualność, status studenta. Odrzucone trafiają do bazy z powodem. Staż z nierozpoznanej branży dostaje priorytet 3.
4. `sekcje.py` dzieli ogłoszenie na „Czego wymaga”, „Czego oczekuje”, „Co oferuje”. `analiza.py` porządkuje to modelem językowym i odrzuca punkty, których nie da się znaleźć w ogłoszeniu.
5. `paczka.przygotuj()` składa CV (`cv.py`), wiadomość (`wiadomosc.py`), PDF (`pdf.py`) i liczy wersję, czyli odcisk całej paczki. `autorzy.py` zapisuje, kto napisał każdy fragment: model, automat czy Ty.
6. Przycisk „Wyślij” tworzy w tabeli `zgody` jednorazową zgodę na tę wersję. `submit/wysylka.py` ją zużywa i wysyła. To jedyna droga na zewnątrz, pilnują tego testy w `tests/test_zgoda.py`. Formularze eRecruiter i e-maile wysyła do końca. Formularze Pracuj.pl i firm oddaje przez `submit/przekazanie.py` do dodatku w Twojej przeglądarce (folder `pomocnik`), który je wypełnia; przycisk wysyłający klika człowiek. Dodatek rozmawia tylko z `/api/pomocnik/*`, a serwer wpuszcza tam wyłącznie jego identyfikator. `wysylka.czekaj_na_maila()` szuka potem potwierdzenia w poczcie.
7. `porzadki.py` zdejmuje z listy wygasłe nabory i powtórki, przypomina o terminach, a po zmianie filtrów ocenia odrzucone oferty od nowa.
8. `harmonogram.py` co minutę sprawdza, czy od ostatniego przebiegu minęła zaplanowana godzina. Dlatego nadrabia po włączeniu i po uśpieniu. Bez internetu czeka.
9. `mail/monitor.py` czyta skrzynkę, dopasowuje maile i zmienia statusy. Treść maili nie trafia do modelu językowego.

## Pliki

```
start.bat, start_probny.bat, start.sh   uruchamianie
config.yaml, .env, master_cv.yaml       ustawienia, klucze, fakty do CV (powstają z plików *.example.*, git je pomija)
app/
  __main__.py       wiersz poleceń            pipeline.py     przebieg szukania
  config.py db.py   ustawienia i baza         harmonogram.py  godziny szukania i poczty
  oferta.py text.py sekcje.py filtry.py       powiadomienia.py
  llm.py analiza.py porzadki.py               pobieranie.py   HTTP, a gdy trzeba Chrome
  autostart.py      start razem z Windowsem (plik Aplikator.cmd w folderze Autostart)
  mastercv.py cv.py wiadomosc.py paczka.py pdf.py szablony/cv.html
  kontrola.py       czy model nie dopisał czegoś spoza Master CV
  autorzy.py        kto napisał dany fragment CV i wiadomość
  sources/   pracuj, linkedin, kandydat_api (Just Join IT, RocketJobs), olx, inne (Talent Days, Jooble, adresy, alerty), firmy, facebook
  submit/    pola (decyzje dla pól), wysylka (zgoda i wysłanie), przekazanie (formularze dla dodatku), formularz (okno aplikacji)
  okna_windows.py   Chrome aplikacji, który został w tle bez okna
  mail/      klient (IMAP i Gmail API, tylko odczyt), klasyfikacja, monitor
  web/       serwer (FastAPI), templates, static
pomocnik/           dodatek do Chrome: strona.js (odczyt pól, wspólny z aplikacją), pomocnik.js (wypełnianie), tlo.js (łączność), znak.js (strona aplikacji)
start/              oferty.example.json: wymyślone ogłoszenia dla trybu próbnego; oferty.json: Twoja własna lista na start
data/               baza, PDF-y, profil przeglądarki, dziennik.log, budowa ostatnich formularzy (powstaje przy starcie)
tests/              docs/ instrukcja i zrzuty ekranu
```

## Baza SQLite (`data/aplikator.db`)

| Tabela | Zawartość |
|---|---|
| `oferty` | jedna oferta: `url` (unikalny), `odcisk` (firma, stanowisko, miasto), sekcje, umowa, stawka, punkty, `status`, `powod`, `wysylka`, `pdf_wyslany`, `klucz_tytulu` (do szukania powtórek) |
| `linki` | ta sama oferta na innych portalach |
| `historia` | każda zmiana statusu z datą, opisem i linkiem do maila |
| `paczki` | CV, wiadomość, odpowiedzi, braki, PDF, `wersja` i `autorzy` (podpisy fragmentów) |
| `zgody` | jednorazowe zgody z przycisku „Wyślij” |
| `pytania`, `pamiec` | pytania z formularzy i odpowiedzi do ponownego użycia |
| `umiejetnosci` | „Znam to” i „Chcę się nauczyć” |
| `maile`, `alerty` | rozpoznane maile i linki do ofert z alertów |
| `przebiegi`, `ustawienia` | kiedy i z jakim wynikiem szukał i sprawdzał pocztę |

Statusy: `czeka_na_decyzje`, `nie_wysylaj`, `do_recznego`, `wyslana`, `dostarczona`, `obejrzana`, `nabor_zamkniety`, `wymaga_dzialania`, `odmowa`, `blad`, `odfiltrowana`.

## Nowe źródło

Plik w `app/sources/` z klasą dziedziczącą po `Zrodlo`: pola `klucz` i `nazwa`, metoda `lista()` oddająca obiekty `Oferta`, opcjonalnie `szczegoly()`. Do `config.yaml` dopisz `zrodla.<klucz>.wlaczone: true`. Rejestruje się samo.
