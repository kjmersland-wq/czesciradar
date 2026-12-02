# Lanseringssjekkliste – CzęściRadar

## 1. Hosting og domene
- [ ] Cloudflare Pages: koble `kjmersland-wq/czesciradar`, build `pip install -r requirements.txt && python build.py`, output `dist`
- [ ] Custom domain `czesciradar.com` (+ redirect `www` → rotdomene)
- [ ] Variabler (Cloudflare **og** GitHub Actions → Variables): `SITE_URL`, `CONTACT_EMAIL`, `AMAZON_PL_TAG`, `AMAZON_DE_TAG`, `PYTHON_VERSION=3.12`

## 2. Partnerprogrammer og utbetaling (bankkonto legges inn HOS DEM – aldri her)
Bankkonto/IBAN, skatteopplysninger og utbetalingsmetode registreres i selve kontoen hos hvert program:
- [ ] **Amazon Associates** (Amazon.pl: affiliate-program.amazon.pl; Amazon.de har egen konto/side) → *Payment Settings*
- [ ] **Awin** → *Account → Payment details*  (kun hvis du får godkjent en annonsør, f.eks. Allegro/Ceneo-partner)
- [ ] **Google AdSense** → *Payments* (krever samtykkebanner/CMP i EU før annonser vises)
Legg ALDRI IBAN, PESEL eller skattenummer i repoet, i `.env`, i GitHub eller Cloudflare.

## 3. Data
- [ ] Erstatt eksempeldata: lag `data/offers.csv` (mal: `data/offers.example.csv`), kjør `python import_offers.py data/offers.csv --dry-run`, deretter `--replace`
- [ ] GitHub → Settings → Secrets: `AWIN_FEED_URL`, `AMAZON_PL_TAG`, `AMAZON_DE_TAG` (valgfritt `EUR_TO_PLN`); nattjobben kjører `fetch_prices.py` + `build.py`
- [ ] Sett `DEMO_DATA=0` → fjerner demo-banner og `noindex`, åpner `robots.txt`

## 4. Juridisk og skatt (dette er ikke juridisk rådgivning)
- [ ] La en polsk jurist/doradca gjennomgå `templates/legal/*` (personvern, linker, kontakt)
- [ ] Følg inntekter med `python accounting_log.py` (kvartalsgrense for działalność nierejestrowana)
- [ ] Husk affiliate-merking (footer + merknad over tilbud er på plass)

## 5. SEO
- [ ] Google Search Console + Bing Webmaster: legg til `https://czesciradar.com/sitemap.xml`
- [ ] Test deling: Facebook Sharing Debugger, LinkedIn Post Inspector, X card preview

## Modellforslag – Cloudflare Pages → Settings → Variables and Secrets (Production)
- [ ] `GITHUB_TOKEN` (type **Secret**): fine-grained token, kun repoet `czesciradar`, permission **Issues: Read and write**
- [ ] `GITHUB_REPO` (type Text): `kjmersland-wq/czesciradar`
- [ ] Opprett labels i GitHub: `model-suggestion`, `approved-model`, `needs-review`
- [ ] (Valgfritt) KV namespace bundet som `SUGGESTION_EMAILS` hvis du vil lagre e-post privat
- [ ] (Anbefalt) Cloudflare → Security → WAF → Rate limiting rule for `/api/suggest-model` (f.eks. 5 forespørsler/min per IP)
