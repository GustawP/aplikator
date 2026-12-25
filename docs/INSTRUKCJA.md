# Instrukcja

Opis projektu po angielsku jest w [README](../README.md), budowa w [ARCHITEKTURA.md](../ARCHITEKTURA.md).

## Uruchomienie (Windows)

1. Pobierz folder z GitHuba (`git clone` albo „Code”, „Download ZIP”) i umieść go np. w `PycharmProjects\aplikator`. Nie w OneDrive, bo synchronizacja może blokować bazę.
2. Kliknij dwa razy `start.bat`. Windows może zapytać o plik nieznanego wydawcy. Za pierwszym razem pobiorą się biblioteki.
3. Otworzy się `http://127.0.0.1:8765`. Okno konsoli zostaw otwarte, bo to ono szuka ofert i sprawdza pocztę.

Aplikacja szuka o 8:30, 13:00 i 18:30. Jeśli była wtedy wyłączona albo komputer spał, nadrabia od razu po starcie. W „Połączeniach” po lewej włączysz start razem z Windowsem: działa wtedy w zminimalizowanym oknie, a listę otwierasz przez `start.bat`.

`start_probny.bat` uruchamia tryb próbny: wszystko działa, ale „Wyślij” tylko symuluje wysyłkę. Ma osobne dane i osobny adres, `http://127.0.0.1:8766`. Na początku są w nim wymyślone ogłoszenia.

Na Linuksie i macOS zamiast tego jest `sh start.sh` i `sh start.sh --dry-run`. Potrzebny jest Chrome albo Edge.

### Twoje dane

Przy pierwszym uruchomieniu z plików `*.example.*` powstają `config.yaml`, `master_cv.yaml` i `.env`. Opisują wymyśloną osobę. Wpisz w nich swoje dane i usuń wiersze `przyklad: true`. Do tego czasu aplikacja nic nie wyśle.

Git pomija te trzy pliki, `start/oferty.json` i cały folder `data/`, więc Twoje dane nie trafią do repozytorium.

### Aktualizacja

Zamknij okno aplikacji, pobierz zmiany (`git pull`) i uruchom ją jeszcze raz. Twoje pliki i `data/` zostają. Nowe ustawienia, jeśli jakieś doszły, zobaczysz w `config.example.yaml`.

## Lista ofert

Oferty do decyzji są w grupach: nabór kończy się w ciągu 3 dni, tylko dla studentów, pozostałe, staże z innych branż. Po terminie oferta sama schodzi do „Odfiltrowane”.

Ta sama oferta z kilku portali jest na liście raz, także pod różnymi nazwami firmy. Po podłączeniu poczty znikają też oferty, na które już aplikowałeś.

Po zmianie filtrów w `config.yaml` aplikacja przy starcie ocenia odrzucone oferty jeszcze raz.

Pod przyciskami każdej oferty widać, kto napisał wiadomość i CV: `Gemini` (albo `Claude`, jeśli podłączysz jego klucz), `automat` czy `Ty`. Automat wybiera gotowe zdania z Master CV. W podglądzie podpis ma też każdy przeredagowany punkt, a gdy tekst modelu odpadł w kontroli, jest napisane dlaczego.

„Przepisz CV przez Gemini” nad listą redaguje modelem wszystkie czekające CV, które ułożyły reguły, od tych z najbliższym końcem naboru. Ofert z Twoimi poprawkami nie rusza i niczego nie wysyła. Przycisk znika, gdy nie ma już czego przepisać.

Jasny i ciemny tryb przełącza ikona w prawym górnym rogu.

## Co uzupełnić w pliku `.env`

| Zmienna | Po co | Bez niej |
|---|---|---|
| `GMAIL_HASLO_APLIKACJI` | statusy z maili i wysyłanie zgłoszeń e-mailem. Hasło utworzysz na https://myaccount.google.com/apppasswords (potrzebna weryfikacja dwuetapowa) | brak statusów, aplikacja może zaproponować coś, na co już aplikowałeś |
| `LLM_DOSTAWCA`, `LLM_KLUCZ` | CV i wiadomość redagowane pod słowa z ogłoszenia (`anthropic`, `openai` albo `gemini`) | CV układają reguły: dobierają i porządkują punkty z Master CV |
| `DISCORD_WEBHOOK` albo `TELEGRAM_TOKEN` i `TELEGRAM_CHAT_ID` | powiadomienia na telefon o nowych ofertach, kończących się naborach i odpowiedziach firm | powiadomienia tylko w oknie konsoli |
| `JOOBLE_KLUCZ` | oferty z Jooble. Klucz z polskiej strony: https://pl.jooble.org/api/about | źródło pominięte |

Po zmianie `.env`, `config.yaml` albo `master_cv.yaml` uruchom aplikację ponownie. Co jest już wpisane, widać w aplikacji po lewej, w „Połączeniach”.

Skąd wziąć klucze:

- **Model językowy.** Gemini ma darmowy poziom: klucz z https://aistudio.google.com/apikey, a w pliku `LLM_DOSTAWCA=gemini`. Lepszy model odpowiada tam na około 20 zapytań dziennie, więc dostaje najlepsze oferty, a resztę i porządkowanie ogłoszeń robi lżejszy. „Połączenia” pokazują, czy klucz działa i czy limit się skończył. Po wpłacie limit znika, ale gdy środki się skończą, Google zatrzymuje klucz, a nie wraca do darmowego poziomu: aplikacja to pokaże i do doładowania CV ułożą reguły. Dla Claude klucz jest w https://platform.claude.com, a w pliku `LLM_DOSTAWCA=anthropic`; tańszy model włączysz przez `LLM_MODEL=claude-haiku-5-5`. Do modelu trafia treść ogłoszenia, punkty z CV i imię z nazwiskiem, bez telefonu i maila.
- **Discord.** Na swoim serwerze: Server Settings, Integrations, Webhooks, New Webhook, Copy Webhook URL.
- **Telegram.** Napisz do @BotFather `/newbot`, a token wpisz w `TELEGRAM_TOKEN`. Potem napisz cokolwiek do swojego bota i otwórz `https://api.telegram.org/bot<TOKEN>/getUpdates`: liczba przy `chat`, `id` to `TELEGRAM_CHAT_ID`.

Zamiast hasła aplikacji możesz użyć Gmail API tylko do odczytu: w Google Cloud utwórz klienta OAuth typu „Aplikacja na komputer”, wpisz `GMAIL_CLIENT_ID` i `GMAIL_CLIENT_SECRET`, a w aplikacji kliknij „Połącz Gmail”. Ekran zgody ustaw na „In production”, inaczej dostęp wygasa po 7 dniach.

## Jak wysyła

- Pierwsze „Wyślij” przy zwiniętej ofercie tylko otwiera podgląd. Drugie wysyła dokładnie tę wersję, którą widzisz.
- **Pracuj.pl i strony firm.** Drugie „Wyślij” otwiera formularz w nowej karcie Twojej przeglądarki, tam, gdzie jesteś zalogowany. Pomocnik wpisuje dane, dodaje CV z podglądu, zaznacza zgody i przechodzi przez kolejne strony. Przycisk wysyłający klikasz Ty. Portale sprawdzają, czy odwiedza je człowiek, dlatego aplikacja nie otwiera ich formularzy we własnym oknie.
- Na stronach firm kliknij ikonę pomocnika albo Alt+A. Bez tego niczego tam nie rusza. Czyta też formularze złożone z komponentów, np. w SmartRecruiters. Na LinkedInie nie działa.
- Pola, których pomocnik nie zna, obrysowuje i wymienia w okienku w rogu. Tego, co poprawisz sam, już nie zmienia.
- Zgody zaznacza wszystkie oprócz marketingowych. Zmienisz to w `config.yaml` (`wysylka.zgody`). Oświadczeń o Tobie, np. o orzeczeniu albo karalności, nie zaznacza nigdy.
- Status zmienia się na „Wysłana”, gdy strona podziękuje za aplikację, albo na „Dostarczona”, gdy przyjdzie mail z potwierdzeniem. Przez 40 minut po kliknięciu aplikacja sprawdza pocztę częściej.
- **eRecruiter spoza Pracuj.pl i e-maile** aplikacja wysyła sama do końca. Jeśli formularz pyta o coś nowego, zatrzymuje się i pokazuje pytanie. Jeśli strona chce sprawdzić, czy jesteś człowiekiem, oddaje formularz do Twojej przeglądarki.
- Pracuj.pl i eRecruiter same dołączają CV zapisane na koncie. Pomocnik zdejmuje je z tego formularza i dodaje to z podglądu. Na koncie nic nie zmienia. Nazwę dołączonego pliku podaje w okienku w rogu, a gdy wymiana się nie uda, mówi o tym i daje ścieżkę do właściwego.
- Wiadomość na Pracuj.pl ma limit 500 znaków, pod polem jest licznik. E-mail zostaje taki, jak na koncie, bo po zmianie portal nie pokazuje aplikacji w historii i nie wysyła maili o statusie. Pomocnik ostrzega, gdy zalogowane jest inne konto niż `GMAIL_ADRES`.
- Po błędzie, restarcie ani według harmonogramu nic nie wysyła się samo.
- Wysłany PDF zostaje w `data/wyslane/`. Przebieg pracy jest w `data/dziennik.log`, a budowa ostatnich formularzy (bez Twoich danych) w `data/formularze/`.

## Pomocnik w przeglądarce

1. Wejdź na `chrome://extensions` i włącz „Tryb dewelopera”.
2. Kliknij „Załaduj rozpakowane” i wybierz folder `pomocnik` z folderu aplikacji.
3. Wróć na stronę aplikacji. W „Połączeniach” zobaczysz, że pomocnik działa.

Łączy się tylko z aplikacją na tym komputerze. Działa na stronach aplikowania Pracuj.pl i w eRecruiterze, a gdzie indziej dopiero po kliknięciu ikony. Po aktualizacji aplikacji wczytuje nową wersję sam, gdy odświeżysz stronę Aplikatora. Gdyby tego nie zrobił, powie o tym przy formularzu: kliknij wtedy przy nim strzałkę odświeżania na `chrome://extensions`. Bez pomocnika też wyślesz: wiadomość i ścieżkę do CV skopiujesz z „Do formularza” przy ofercie.

## CV

- Fakty są tylko w `master_cv.yaml`. Czego tam nie ma, tego generator nie wstawi. Dopisz tam nowe rzeczy, a zacznie ich używać.
- Teksty od modelu przechodzą kontrolę słowo po słowie (`app/kontrola.py`). Zdanie, które mówi więcej niż Master CV, wypada. Jeśli po tym zostaje za mało, model poprawia tekst raz, a potem wraca wersja z Master CV.
- „W ogłoszeniu, a nie ma w Twoim CV”: „Znam to” dopisuje umiejętność do CV, „Chcę się nauczyć” wspomina o niej w wiadomości.
- Pytania o lata doświadczenia dostają odpowiedź z listy `doswiadczenie_wg_dziedzin`. „Brak doświadczenia” nigdy nie zaznacza się samo.

## Ustawienia w `config.yaml`

Godziny szukania i sprawdzania poczty, filtry, źródła i lista firm. Nową firmę dopisujesz jednym wierszem w `firmy`, podając jej system rekrutacyjny. Dowolne strony z ogłoszeniami wpisz w `zrodla.adresy.lista`.

Just Join IT w pliku `robots.txt` prosi automaty, żeby nie czytały jego API, z którego korzysta to źródło. Po włączeniu aplikacja robi to trzy razy dziennie i z przerwami.

W przykładowym `config.yaml` wyłączone są źródła, które nie zgadzają się na automaty: LinkedIn, Just Join IT i grupy na Facebooku, a także automatyczne Easy Apply. LinkedIn i Facebook mogą za nie ograniczyć konto.

## Sprawdzanie modułów

W folderze aplikacji, w konsoli:

| Co | Komenda |
|---|---|
| Szukanie w jednym źródle | `start.bat --szukaj --zrodla pracuj` (także `firmy`, `linkedin`, `justjoin`, `rocketjobs`, `olx`, `talentdays`) |
| Poczta | `start.bat --poczta` |
| Wszystkie testy | `uv run --no-project --python 3.12 --with-requirements requirements.txt --with pytest python -m pytest` |
| Jeden moduł | dopisz plik, np. `tests/test_zgoda.py` |

Do testów w przeglądarce potrzebny jest Chromium: `python -m playwright install chromium`.
