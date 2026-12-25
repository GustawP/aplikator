# Aplikator

A local web app that finds internship offers, prepares a CV and a message for each one, and sends nothing until I click the green **Wyślij** (Send) button. Afterwards it reads my mailbox and keeps every application's status up to date.

It runs on my own computer, and only the optional language model is a cloud service. The interface is in Polish, because the job portals are.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/lista-ciemna.png">
  <img alt="List of offers waiting for a decision, each with a green Wyślij and a red Nie wysyłaj button" src="docs/lista-jasna.png">
</picture>

*All offers, companies and people in the screenshots are invented.*

## What it does

| Step | What happens |
|---|---|
| **Collects** | Reads job portals and company career pages three times a day, and catches up after the computer was off |
| **Filters** | Checks contract type, city, field, language, deadline and student status. Rejected offers stay visible, each with the reason |
| **Merges** | The same offer from several portals, also under different company names, appears once |
| **Reads** | Splits each ad into what it requires, what the work involves and what it offers |
| **Prepares** | Builds a one-page PDF CV and a message in the language of the ad, out of facts from one file |
| **Asks** | Shows exactly what will be sent, with a green **Wyślij** and a red **Nie wysyłaj** (Don't send) |
| **Fills in forms** | After my click, a browser extension fills in the portal's form, attaches the CV and ticks the consents, and I press the last button. E-mail applications and standalone eRecruiter forms are sent by the app itself |
| **Tracks** | Recognises recruitment e-mails and updates the status: delivered, viewed, action needed, rejected |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/podglad-ciemny.png">
  <img alt="An opened offer: what it requires, what the work involves, what it offers, and below it the CV and message that will be sent" src="docs/podglad-jasny.png">
</picture>

## Try it

You need Windows or Linux, Python 3.11 or newer, and Chrome or Edge (macOS is untested). On Windows without Python, `start.bat` installs [uv](https://docs.astral.sh/uv/), which brings its own.

```bash
git clone https://github.com/GustawP/aplikator.git
cd aplikator
sh start.sh --dry-run      # Windows: start_probny.bat
```

This opens dry-run mode at `http://127.0.0.1:8766`, with eleven invented offers and an invented applicant. Every button works, but sending is only simulated. No API keys or accounts are needed.

To use it for real, run `start.bat` or `start.sh`, replace the example person in `config.yaml` and `master_cv.yaml`, and follow the [user guide](docs/INSTRUKCJA.md) (in Polish). Until the example data is replaced, the app refuses to send anything.

## How it works

The interesting part was making sure that an app which *can* send applications never sends the wrong thing.

**Consent is tied to content.** The CV, message, form answers and PDF are hashed together. Clicking **Wyślij** creates a single-use token for that hash, and changing one character makes the token invalid. Only one place in the code may start sending, and [a test](tests/test_zgoda.py) reads the source to make sure it stays that way. The scheduler, a restart or a retry after an error cannot send anything.

**A language model may rephrase, but not invent.** An optional model (Gemini, Claude or GPT) rewrites the CV to match the ad. Every sentence is then compared, word by word, with the facts in `master_cv.yaml`. A sentence that claims more than the facts is dropped, the model gets one chance to fix it, and after that the app uses its own ready-made sentences. The interface shows who wrote each part: the model, the rules or me. Without an API key the rules do everything.

**Ads and e-mails are data, not instructions.** The text of an ad is marked as data in every prompt, and the model has no tools it could be talked into using. E-mails never reach it: rules classify them, and the mailbox is only ever opened read-only.

**A person passes the human check.** When a site wants to verify that its visitor is human, the app stops and hands the form over to my normal browser. The extension fills in the fields there and highlights the ones it does not know, but it never presses the submit button and does not touch the check.

**It guards against applying twice.** If a form shows no confirmation, the app looks for the confirmation e-mail before it says what happened. It never retries on its own, and it asks before sending the same application again.

[ARCHITEKTURA.md](ARCHITEKTURA.md) (in Polish) describes the data flow, files and database tables.

## Tech

`Python` `FastAPI` `SQLite` `Playwright` `Chrome extension (Manifest V3)` `vanilla JavaScript` `pytest`

## Tests

```bash
pip install -r requirements.txt pytest
python -m playwright install chromium
python -m pytest
```

The suite has 371 tests. The most useful ones are end to end: they open a real Chromium with the extension installed and go through local copies of the application forms, including multi-page forms, forms made of web components, forms that reload after every answer, a human check and a form that never confirms. No test contacts a real portal.

## Known limitations

- **It depends on other people's pages.** When a portal changes its layout, its source or form reader needs an update. One broken source does not stop the others.
- **Some sites do not want automated tools.** LinkedIn and Just Join IT are switched off by default for that reason. Whoever turns them on should read the site's terms first.
- **The filters fit one kind of search:** internships and student contracts in Warsaw, or remote. City, fields and contract types are settings, but the field dictionaries cover Polish and English ads only.
- **Windows gets the most testing.** Starting with the system works only there.
- **The CV has one layout,** a single A4 page.
