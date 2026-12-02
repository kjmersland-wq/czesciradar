# CzęściRadar

Statisk prisammenligning for deler til robotstøvsugere (PL/EU) – pris **per stykk**, EUR→PLN, kompatibilitetsmatrise.
Python 3.10+ og `jinja2` er alt som trengs.

```bash
pip install -r requirements.txt
python seed.py                       # lager data/parts.db (valgfritt – build.py gjør det selv hvis den mangler)
python -m unittest discover -s tests -v
python build.py                      # genererer dist/
python -m http.server 8000 --directory dist   # forhåndsvis på http://localhost:8000
```

> Før lansering: se **[LAUNCH.md](LAUNCH.md)**.

## Cloudflare Pages
| Innstilling | Verdi |
|---|---|
| Build command | `pip install -r requirements.txt && python build.py` |
| Build output directory | `dist` |
| Env: `PYTHON_VERSION` | `3.12` (eller la `.python-version` styre) |
| Env: `SITE_URL` | f.eks. `https://dittdomene.pl` (canonical, sitemap, JSON-LD) |
| Env: `EUR_PLN_RATE` | `4.30` (valgfri) |
| Env: `DEMO_DATA` | `0` for å skjule demo-banneret |
| Env: `ALLEGRO_LINK_TEMPLATE` / `CENEO_LINK_TEMPLATE` | partnerlenke-mal, f.eks. `https://…&to={url_enc}` (valgfri) |
| Env: `AMAZON_PL_TAG` / `AMAZON_DE_TAG` | partner-ID-er (valgfri, offentlige) |

## GitHub
`.github/workflows/nightly-update.yml` kjører testene og `python build.py` kl. 03:00 UTC og committer endringer i `data/` og `dist/`.
Kjør også manuelt via *Actions → Nightly update → Run workflow*.

## Viktig: tilbudsdata er eksempeldata
Tilbudene i `seed.py` er realistiske, men **ikke hentet live**, og lenkene går til søkesider hos butikkene.
Før lansering: bytt `OFFERS` ut med en ekte feed (Amazon PA-API, Ceneo/Allegro-partnerfeed, CSV) og sett `DEMO_DATA=0`.

## Struktur
```
build.py  seed.py  parser.py  schema.sql  requirements.txt
data/parts.db            SQLite (brands, models, part_types, compatible_groups, model_groups, stores, offers)
templates/               base, index, model, 404 + partials/{svgs,macros}.html
assets/                  style.css, app.js, favicon.svg
tests/                   test_parser.py, test_seed.py
dist/                    generert (Cloudflare Pages output)
```
Parseren støtter: `4 szt`, `4 sztuki`, `4x`, `4er Pack`, `6 pack`, `zestaw 2`, `6 Stück`, `pack of 8`, `Doppelpack` m.fl. – se `tests/test_parser.py`.
`parser.py` må ligge lokalt med dette navnet; krever Python ≥ 3.10 (eldre versjoner har en innebygd modul med samme navn).

## Hemmeligheter og personvern (PESEL)
* `cp .env.example .env` og fyll ut. `.env` og `private/` ligger i `.gitignore`.
* `OWNER_PESEL` / `OWNER_FULL_NAME` leses **kun** av `accounting_log.py`. `build.py` ignorerer alle `OWNER_*`-variabler,
  og `tests/test_privacy.py` feiler hvis noe som ligner et PESEL (eller dine faktiske verdier) finnes i `dist/` eller `templates/`.
* Partner-ID-er (Amazon-tag m.fl.) er ikke hemmelige – de står i lenkene – men holdes utenfor koden. På Cloudflare/GitHub:
  sett dem som miljøvariabler / *Actions variables*, aldri PESEL.
* Aldri legg PESEL i GitHub Secrets/Cloudflare – det trengs ikke for å bygge siden.

## Ewidencja sprzedaży (lokalt)
```bash
python accounting_log.py add --date 2026-03-31 --source amazon --amount 42,50
python accounting_log.py add --date 2026-03-31 --source amazon --amount 12.40 --currency EUR --rate 4.2815
python accounting_log.py report --year 2026
```
Filen `private/ewidencja_sprzedazy_2026.csv` (rettigheter 0600) summeres per kalenderkvartal. Grensen er 10 813,50 PLN (225 % av 4 806 PLN);
varsler ved 75 %, 90 % og overskridelse. Endre med `QUARTERLY_LIMIT_PLN`. Verktøyet er et hjelpemiddel – sjekk selv vilkårene
for działalność nierejestrowana (bl.a. at du ikke har hatt registrert virksomhet siste 60 mnd) og skatt med doradca podatkowy.
AdSense/Awin-ID-ene leses, men ingen annonse- eller sporingskode injiseres før en samtykkeløsning (CMP) er på plass.

## Merkevare (logo, ikoner, delingsbilder)
Generert med `python tools/make_brand_assets.py` (krever `fonttools pillow playwright`; kun lokalt – resultatet er committet, så Cloudflare trenger det ikke).
`assets/brand/` logo (SVG med tekst som vektorbaner + PNG), `assets/icons/` favicon (SVG/ICO/16/32/48), `apple-touch-icon` 180, `icon-192/512`, `icon-maskable-512`,
`assets/og/` default 1200×630, twitter 1200×600, linkedin 1200×627, square 1080×1080, story 1080×1920, x-header 1500×500, facebook-cover 1640×624, avatar 800×800
og `og/model/<slug>.png` (1200×630) for hver modellside. Slagord: **«Cena za sztukę. Bez zgadywania.»** Endret du priser/modeller? Kjør skriptet på nytt for å oppdatere modellbildene.

## Ekte tilbudsdata
`python import_offers.py data/offers.csv --dry-run` validerer og viser enhetspris; `--replace` bytter ut eksempeldata. Mal: `data/offers.example.csv`.
Nattjobben kjører `python fetch_prices.py && python build.py`: `fetch_prices.py` henter Awin-feeden (`AWIN_FEED_URL`, GitHub-secret; tom = hoppes over) og lagrer rader med `source='awin'`. Test lokalt uten nettverk: `python fetch_prices.py --sample`. Manuelt CSV-import via `import_offers.py` fungerer fortsatt. Env `CONTACT_EMAIL` vises på kontakt- og personvernsiden.


## Modellforslag ("Brakuje Twojego modelu?")

1. Skjemaet (forsiden under søk uten treff, nederst på siden, lenke i footeren) sender `fetch('/api/suggest-model')`.
2. `functions/api/suggest-model.js` (Cloudflare Pages Function) validerer (lengde, lenker/HTML, honeypot), sjekker `/models.json` (eksport av alle modeller fra `build.py`)
   og svarer med lenke hvis modellen finnes. Ellers opprettes et GitHub Issue med label `model-suggestion`.
   E-post lagres **aldri** i Issuet (kan være offentlig); den lagres kun hvis du binder en Cloudflare KV `SUGGESTION_EMAILS` (valgfritt).
3. `process_suggestions.py` (kjører først i nattjobben og når et Issue får `approved-model`) validerer, kobler modellen til riktig `compatible_group`
   (nøkkelord: S8 → S8-gruppene, Q Revo → Q Revo-gruppene, ellers merkets standardgrupper), legger den i `data/parts.db`, kommenterer og lukker Issuet.
   Ingen koblingsmulighet (f.eks. Ecovacs) → label `needs-review`, Issuet blir åpent. Godkjente modeller lagres i `data/accepted_models.json`, så `python seed.py` ikke sletter dem.
   Test lokalt: `python process_suggestions.py --dry-run` (krever `GITHUB_TOKEN` + `GITHUB_REPO`).
