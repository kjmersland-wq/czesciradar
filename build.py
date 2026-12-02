#!/usr/bin/env python3
"""Genererer hele den statiske nettsiden i dist/ fra data/parts.db.

    python build.py

Cloudflare Pages:  Build command  = python build.py
                   Output dir     = dist
Miljøvariabler (alle valgfrie):
    SITE_URL        https://din-side.pages.dev   (canonical, sitemap, JSON-LD)
    EUR_PLN_RATE    4.30                          (kurs, komma eller punktum)
    DEMO_DATA       1 | 0                         (1 = noindex + robots Disallow til ekte priser er på plass)
    AMAZON_PL_TAG / AMAZON_DE_TAG                 (partner-ID på Amazon-lenker; PL faller tilbake til czesciradar-21)
    CONTACT_EMAIL                                 (vises på kontakt-/personvernsiden)
    ALLEGRO_LINK_TEMPLATE / CENEO_LINK_TEMPLATE   (partnerlenke-mal med {url_enc}, kun https)
    .env i prosjektroten leses automatisk (OWNER_* ignoreres bevisst)
"""
from __future__ import annotations

import hashlib
import json
from html.parser import HTMLParser
import os
import shutil
import sqlite3
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape

from envfile import load_env
from parser import CurrencyConverter, parse_pack, round_money, unit_price

ROOT = Path(__file__).resolve().parent
# Les .env, men ALDRI OWNER_* (PESEL/navn er kun for accounting_log.py).
load_env(ROOT / ".env", exclude_prefixes=("OWNER_",))
DB_PATH = ROOT / "data" / "parts.db"
DIST = ROOT / "dist"

SITE_NAME = "CzęściRadar"
SITE_URL = (os.environ.get("SITE_URL") or "https://czesciradar.com").rstrip("/")
CONTACT_EMAIL = (os.environ.get("CONTACT_EMAIL") or "").strip()
DEMO = ((os.environ.get("DEMO_DATA") or "1").strip().lower() not in ("0", "false", "no"))
# Leses for fremtidig bruk; ingen annonse-/Awin-kode injiseres før samtykkeløsning (CMP) er på plass.
AWIN_PUBLISHER_ID = os.environ.get("AWIN_PUBLISHER_ID", "")
ADSENSE_CLIENT_ID = os.environ.get("ADSENSE_CLIENT_ID", "")

MONTHS_PL = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
             "września", "października", "listopada", "grudnia"]

FILTERS = [  # filter_group -> (key, PL, EN)
    ("hepa", "Filtry HEPA", "HEPA filters"),
    ("bag", "Worki", "Bags"),
    ("brush", "Szczotki", "Brushes"),
    ("mop", "Mopy", "Mop pads"),
]

EXPLAINER = [  # (tittel, butikk, pris, valuta)
    ("Zestaw 4x Filtr HEPA zamiennik do Roborock S8 S7 MaxV Ultra", "Amazon.pl", "49.99", "PLN"),
    ("4er Pack Seitenbürsten für Roborock S7 S8 Q7 Max Q Revo", "Amazon.de", "9.99", "EUR"),
    ("6 pack HEPA filters for iRobot Roomba j7+ j9+", "Amazon.de", "12.99", "EUR"),
]


# ------------------------------------------------------------------ formatting
def _num(value: Decimal | float | str, places: int = 2) -> str:
    d = round_money(value) if places == 2 else Decimal(value)
    s = f"{d:,.{places}f}"  # 1,234.50
    return s.replace(",", " ").replace(".", ",")


def f_pln(v) -> str:
    return f"{_num(v)} zł"


def f_pln_num(v) -> str:
    return _num(v)


def f_pln_short(v) -> str:
    return _num(v)


def f_eur(v) -> str:
    return f"{_num(v)} €"


def f_money(v, currency: str) -> str:
    return f_eur(v) if currency == "EUR" else f_pln(v)


def make_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(ROOT / "templates"),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(pln=f_pln, pln_num=f_pln_num, pln_short=f_pln_short, eur=f_eur, money=f_money)
    return env


# ------------------------------------------------------------------ data
def ensure_db() -> None:
    if not DB_PATH.exists():
        print("data/parts.db mangler – kjører seed.py …")
        import seed

        seed.build()


def pl_date(iso: str) -> str:
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{d} {MONTHS_PL[m - 1]} {y}"


LINK_TEMPLATE_ENV = {"allegro": "ALLEGRO_LINK_TEMPLATE", "ceneo": "CENEO_LINK_TEMPLATE"}


def wrap_affiliate(template: str, url: str) -> str:
    """Pakker en butikk-URL inn i en partnerlenke, f.eks.
    https://tracker.example/click?pid=123&to={url_enc}  (kun https; krever {url} eller {url_enc})."""
    template = (template or "").strip()
    if not template.startswith("https://") or not ("{url_enc}" in template or "{url}" in template):
        return url  # ugyldig mal -> bruk vanlig lenke i stedet for å lage en ødelagt en
    return template.replace("{url_enc}", quote_plus(url)).replace("{url}", url)


# Amazon Associates-tagger. PL har en fast fallback (vår egen partner-ID) hvis AMAZON_PL_TAG ikke er satt lokalt;
# AMAZON_DE_TAG har ingen fallback (en tag fra feil marked gir ingen provisjon) – sett den i Cloudflare/GitHub.
AMAZON_TAG_ENV = {"amazon.pl": ("AMAZON_PL_TAG", "czesciradar-21"), "amazon.de": ("AMAZON_DE_TAG", "")}
AMAZON_STORE_HOST = {"amazon_pl": "amazon.pl", "amazon_de": "amazon.de"}


def amazon_market(url: str, store_key: str = "") -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for market in AMAZON_TAG_ENV:
        if host == market or host.endswith("." + market):
            return market
    return AMAZON_STORE_HOST.get(store_key)


def offer_link(store: dict, title: str, stored_url: str | None = None) -> str:
    """Lagret affiliate_url (feed/seed) eller bygd søkelenke. Alle amazon.pl/amazon.de-lenker får alltid
    riktig tag (AMAZON_PL_TAG / AMAZON_DE_TAG); en eventuell tag i den lagrede lenken byttes ut."""
    fallback = store["url_template"].replace("{q}", quote_plus(title))
    url = stored_url or fallback
    host = (urlsplit(url).hostname or "").lower()
    if urlsplit(url).scheme != "https" or host == "example.com" or host.endswith((".example.com", ".example", ".invalid", ".test")):
        url = fallback  # ingen døde/placeholder-lenker: bruk butikkens ekte søkeside
    market = amazon_market(url, store["key"])
    if market:
        env_name, default = AMAZON_TAG_ENV[market]
        parts = urlsplit(url)
        q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "tag"]
        tag = (os.environ.get(env_name) or default).strip()
        if tag:
            q.append(("tag", tag))
        url = urlunsplit(parts._replace(query=urlencode(q)))
    template = LINK_TEMPLATE_ENV.get(store["key"])
    if template:
        url = wrap_affiliate(os.environ.get(template, ""), url)
    return url


def load(conv: CurrencyConverter) -> dict:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = lambda sql: [dict(r) for r in con.execute(sql)]  # noqa: E731

    brands = {b["id"]: b for b in rows("SELECT * FROM brands ORDER BY id")}
    parts = {p["id"]: p for p in rows("SELECT *, slug AS key FROM part_types ORDER BY sort_order")}
    stores = {s["id"]: s for s in rows("SELECT * FROM stores")}
    models = {m["id"]: m for m in rows("SELECT *, model_name AS name, release_year AS year FROM models ORDER BY brand_id, popularity DESC")}
    groups = {g["id"]: g for g in rows("SELECT * FROM compatible_groups ORDER BY id")}

    for m in models.values():
        m["brand"] = brands[m["brand_id"]]
        m["groups"] = []
    for g in groups.values():
        g["brand"], g["part"], g["models"], g["offers"] = brands[g["brand_id"]], parts[g["part_type_id"]], [], []
    for r in rows("SELECT model_id, compatible_group_id AS group_id FROM model_compatibility"):
        models[r["model_id"]]["groups"].append(groups[r["group_id"]])
        groups[r["group_id"]]["models"].append(models[r["model_id"]])

    drift = 0
    for o in rows("""SELECT *, compatible_group_id AS group_id, total_price AS price, affiliate_url AS url,
                            last_updated AS updated_at FROM offers ORDER BY id"""):
        store, group = stores[o["store_id"]], groups[o["group_id"]]
        info = parse_pack(o["title"])  # parser.py er fasit; lagret pack_quantity er bare en kopi
        drift += info.qty != o["pack_quantity"]
        price = Decimal(str(o["price"]))
        qty = info.qty
        o.update(
            store=store,
            qty=qty,
            total_native=round_money(price),
            unit_native=unit_price(price, qty),
            unit_pln=conv.unit_price_pln(price, o["currency"], qty),
            total_pln=conv.to_pln(price, o["currency"]),
            is_original=bool(o["is_original"]),
            link=offer_link(store, o["title"], o["url"]),
            is_best=False,
        )
        group["offers"].append(o)
    if drift:
        print(f"ADVARSEL: {drift} tilbud har lagret pack_quantity som avviker fra parseren – bruker parseren.", file=sys.stderr)

    for g in groups.values():
        if not g["offers"]:  # gruppe uten tilbud (f.eks. etter feed-import) vises ikke
            continue
        g["offers"].sort(key=lambda o: (o["unit_pln"], o["total_pln"]))
        if len(g["offers"]) < 2:
            print(f"ADVARSEL: gruppe {g['code']} har under 2 tilbud", file=sys.stderr)
        g["best"] = g["offers"][0]
        g["best"]["is_best"] = len(g["offers"]) >= 2
        originals = [o["unit_pln"] for o in g["offers"] if o["is_original"]]
        g["ref_unit"] = min(originals) if originals else None
        g["savings_pct"] = (
            int(((g["ref_unit"] - g["best"]["unit_pln"]) / g["ref_unit"] * 100).quantize(Decimal(1)))
            if g["ref_unit"] and g["best"]["unit_pln"] < g["ref_unit"] and not g["best"]["is_original"]
            else 0
        )
        g["models"].sort(key=lambda m: m["id"])

    for m in models.values():
        m["groups"] = [g for g in m["groups"] if g["offers"]]
        m["groups"].sort(key=lambda g: (g["part"]["sort_order"], g["id"]))
        by_part: dict[str, dict] = {}
        for g in m["groups"]:
            p = g["part"]
            cur = by_part.get(p["key"])
            if cur is None or g["best"]["unit_pln"] < cur["unit_pln"]:
                by_part[p["key"]] = dict(key=p["key"], name_pl=p["name_pl"], name_en=p["name_en"],
                                         unit_pln=g["best"]["unit_pln"], order=p["sort_order"])
        m["best_by_part"] = sorted(by_part.values(), key=lambda x: x["order"])
        m["offer_count"] = sum(len(g["offers"]) for g in m["groups"])

    updated = con.execute("SELECT MAX(last_updated) FROM offers").fetchone()[0] or date.today().isoformat()
    con.close()
    return dict(brands=brands, parts=parts, stores=stores, models=models, groups=groups, updated=updated)


# ------------------------------------------------------------------ page data
def deals(groups: dict) -> list[dict]:
    cands = [g for g in groups.values() if g["offers"] and g["savings_pct"] > 0]
    cands.sort(key=lambda g: (-g["savings_pct"], g["code"]))
    out, per_part = [], defaultdict(int)
    for g in cands:
        if per_part[g["part"]["key"]] >= 2:
            continue
        per_part[g["part"]["key"]] += 1
        model = max(g["models"], key=lambda m: m["popularity"])
        out.append(dict(group=g, best=g["best"], ref_unit=g["ref_unit"], savings_pct=g["savings_pct"], model=model))
        if len(out) == 6:
            break
    return out


def faq_for(m: dict, conv: CurrencyConverter) -> list[dict]:
    brand, name = m["brand"]["name"], m["name"]
    shared = [g for g in m["groups"] if len(g["models"]) > 1][:3]
    if shared:
        bits_pl = "; ".join(
            f"{g['part']['name_pl'].lower()} pasuje też do " + ", ".join(x["name"] for x in g["models"] if x is not m)
            for g in shared)
        bits_en = "; ".join(
            f"the {g['part']['name_en'].lower()} also fits " + ", ".join(x["name"] for x in g["models"] if x is not m)
            for g in shared)
        a_pl = f"Tak, często. Na przykład: {bits_pl}. Dzięki temu możesz kupić większy zestaw i podzielić go między modele."
        a_en = f"Often, yes. For example: {bits_en}. That means you can buy a bigger pack and share it across models."
    else:
        a_pl = f"{brand} {name} ma własne części – żadna z nich nie jest wspólna z innymi modelami na tej stronie."
        a_en = f"The {brand} {name} uses its own parts – none are shared with other models on this site."
    best_sav = max((g["savings_pct"] for g in m["groups"]), default=0)
    a2_pl = (f"Oryginał daje pewność dopasowania, a dobry zamiennik zwykle wystarcza w zupełności. "
             f"Przy {brand} {name} najtańsza sztuka zamiennika jest nawet o {best_sav}% tańsza od oryginału – sprawdź to w tabelach powyżej."
             if best_sav else "Oryginał daje pewność dopasowania; porównaj ceny za sztukę w tabelach powyżej.")
    a2_en = (f"An original guarantees fit, and a good compatible part usually does the job. "
             f"For the {brand} {name} the cheapest compatible piece is up to {best_sav}% cheaper than the original – see the tables above."
             if best_sav else "An original guarantees fit; compare the per-piece prices in the tables above.")
    rate = f_pln_num(conv.eur_pln)
    return [
        dict(q_pl=f"Czy części do {brand} {name} pasują do innych modeli?", q_en=f"Do {brand} {name} parts fit other models?", a_pl=a_pl, a_en=a_en),
        dict(q_pl="Oryginał czy zamiennik – co się bardziej opłaca?", q_en="Original or compatible – which is better value?", a_pl=a2_pl, a_en=a2_en),
        dict(q_pl="Jak porównujecie ceny z Amazon.de i Amazon.pl?", q_en="How do you compare Amazon.de and Amazon.pl prices?",
             a_pl=f"Z tytułu oferty odczytujemy liczbę sztuk, dzielimy przez nią cenę zestawu, a euro przeliczamy po kursie 1 € = {rate} zł. Dzięki temu każda oferta ma tę samą miarę: cenę za sztukę w złotówkach.",
             a_en=f"We read the number of pieces from the listing title, divide the pack price by it and convert euro at €1 = PLN {rate}. Every offer then shares one yardstick: price per piece in PLN."),
    ]


def jsonld_model(m: dict, faq: list[dict], url: str) -> dict:
    sections = m["groups"]
    robot = {"@type": "Product", "name": f"{m['brand']['name']} {m['name']}", "category": "Robot vacuum cleaner",
             "brand": {"@type": "Brand", "name": m["brand"]["name"]}}
    items = []
    for i, g in enumerate(sections, 1):
        prices = [o["unit_pln"] for o in g["offers"]]
        items.append({
            "@type": "ListItem", "position": i,
            "item": {
                "@type": "Product",
                "name": f"{g['part']['name_pl']} – {g['brand']['name']} {g['series_label']}",
                "category": "Spare part",
                "description": f"Cena za sztukę w PLN; {len(g['offers'])} ofert.",
                "brand": {"@type": "Brand", "name": g["brand"]["name"]},
                "isAccessoryOrSparePartFor": robot,
                "offers": {"@type": "AggregateOffer", "priceCurrency": "PLN",
                           "lowPrice": str(min(prices)), "highPrice": str(max(prices)), "offerCount": len(prices)},
            },
        })
    return {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Strona główna", "item": SITE_URL + "/"},
                {"@type": "ListItem", "position": 2, "name": m["brand"]["name"], "item": SITE_URL + "/#modele"},
                {"@type": "ListItem", "position": 3, "name": m["name"], "item": url}]},
            {"@type": "CollectionPage", "name": f"Części do {m['brand']['name']} {m['name']}", "url": url,
             "inLanguage": "pl-PL", "about": robot},
            {"@type": "ItemList", "name": f"Części zamienne do {m['brand']['name']} {m['name']}", "itemListElement": items},
            {"@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": f["q_pl"], "acceptedAnswer": {"@type": "Answer", "text": f["a_pl"]}} for f in faq]},
        ],
    }


# ------------------------------------------------------------------ build
class _Spans(HTMLParser):
    """Finner start/slutt-offset for elementer med klassen i-pl / i-en (uten å endre resten av HTML-en)."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.text, self.stack, self.found = text, [], []
        self.lines = [0]
        for ln in text.split("\n")[:-1]:
            self.lines.append(self.lines[-1] + len(ln) + 1)

    def _off(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self._off()
        end = start + len(self.get_starttag_text())
        cls = (dict(attrs).get("class") or "").split()
        rec = None
        if "i-pl" in cls or "i-en" in cls:
            rec = dict(tag=tag, kind="pl" if "i-pl" in cls else "en", start=start, tag_end=end)
            self.found.append(rec)
        if tag not in self.VOID:
            self.stack.append((tag, rec))

    def handle_startendtag(self, tag, attrs):
        pass  # <br/>, <path/> osv. har ingen innhold

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, -1, -1):
            if self.stack[k][0] == tag:
                _, rec = self.stack[k]
                del self.stack[k:]
                if rec:
                    rec["inner_end"] = self._off()
                    rec["end"] = rec["inner_end"] + len(f"</{tag}>")
                return


def single_language(html: str) -> str:
    """Gjør siden ren polsk i HTML: hvert ``.i-en``-element flyttes til ``data-t-en`` på det foregående ``.i-pl``-søskenet.
    JS bytter inn engelsk ved EN-valg. Resultat: ingen blandet PL/EN-tekst for lesere, roboter eller SEO."""
    p = _Spans(html)
    p.feed(html)
    p.close()
    recs = [r for r in p.found if "end" in r]
    edits = []  # (start, end, replacement)
    for k, r in enumerate(recs):
        if r["kind"] != "en":
            continue
        prev = next((x for x in reversed(recs[:k]) if x["kind"] == "pl" and x["end"] <= r["start"]), None)
        if prev and prev["tag"] == r["tag"] and not html[prev["end"]:r["start"]].strip():
            inner = html[r["tag_end"]:r["inner_end"]].replace("&", "&amp;").replace('"', "&quot;")
            edits.append((prev["tag_end"] - 1, prev["tag_end"] - 1, f' data-t-en="{inner}"'))
        edits.append((r["start"], r["end"], ""))
    for s, e, rep in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        html = html[:s] + rep + html[e:]
    return html


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".html":
        content = single_language(content)
    path.write_text(content, encoding="utf-8")


def main() -> None:
    ensure_db()
    conv = CurrencyConverter.from_env()
    d = load(conv)
    env = make_env()

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    shutil.copytree(ROOT / "assets", DIST / "assets")
    # filer som må ligge i rota uendret (f.eks. Google Search Console-verifisering): static/* -> dist/*
    static_dir = ROOT / "static"
    if static_dir.is_dir():
        for f in sorted(static_dir.iterdir()):
            if f.is_file():
                shutil.copy(f, DIST / f.name)
    # filer nettlesere/plattformer forventer i roten
    for src, dst in (("icons/favicon.ico", "favicon.ico"), ("icons/apple-touch-icon.png", "apple-touch-icon.png"),
                     ("site.webmanifest", "site.webmanifest")):
        shutil.copy(ROOT / "assets" / src, DIST / dst)
    asset_v = hashlib.md5(b"".join((ROOT / "assets" / n).read_bytes() for n in ("style.css", "app.js"))).hexdigest()[:8]

    brands = list(d["brands"].values())
    for b in brands:
        b["model_count"] = sum(1 for m in d["models"].values() if m["brand_id"] == b["id"])
    models = sorted(d["models"].values(), key=lambda m: (m["brand_id"], -m["popularity"]))

    common = dict(
        site=dict(name=SITE_NAME, demo=DEMO), contact_email=CONTACT_EMAIL, rate=conv.eur_pln, brands=brands, asset_v=asset_v,
        updated_pl=pl_date(d["updated"]), updated_iso=d["updated"],
        og_image=SITE_URL + "/assets/og/default.png",
        og_alt="CzęściRadar – cena za sztukę. Bez zgadywania. Części do robotów sprzątających.",
    )

    # ---- forside
    total_offers = sum(len(g["offers"]) for g in d["groups"].values())
    examples = []
    for title, store, price, cur in EXPLAINER:
        info = parse_pack(title)
        examples.append(dict(title=title, store=store, price=Decimal(price), currency=cur, qty=info.qty,
                             unit_native=unit_price(price, info.qty), unit_pln=conv.unit_price_pln(price, cur, info.qty)))
    models_json = [dict(slug=m["slug"], name=m["name"], brand=m["brand"]["name"], brandSlug=m["brand"]["slug"],
                        accent=m["brand"]["accent"], year=m["year"], pop=m["popularity"]) for m in models]
    index_html = env.get_template("index.html").render(
        **common,
        page_title=f"{SITE_NAME} – cena za sztukę. Bez zgadywania. | Części do Roborock, Dreame, Xiaomi, iRobot",
        page_description="Filtry, szczotki, worki i mopy do robotów Roborock, Dreame, Xiaomi i iRobot. Porównujemy cenę za sztukę – Amazon.pl i Amazon.de. Bez zgadywania.",
        canonical=SITE_URL + "/", body_class="home",
        jsonld={"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME, "url": SITE_URL + "/",
                "inLanguage": "pl-PL", "image": SITE_URL + "/assets/og/default.png",
                "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL + "/",
                              "logo": {"@type": "ImageObject", "url": SITE_URL + "/assets/icons/icon-512.png", "width": 512, "height": 512}},
                "description": "Porównywarka cen części do robotów sprzątających – cena za sztukę, PLN i EUR."},
        models=models, models_json=models_json, deals=deals(d["groups"]), examples=examples,
        quick=["S8", "Dreame L20", "Roomba j7+", "Q Revo"],
        stats=dict(models=len(models), groups=sum(1 for g in d["groups"].values() if g["offers"]), offers=total_offers),
    )
    write(DIST / "index.html", index_html)

    # ---- modellsider
    tpl = env.get_template("model.html")
    for m in models:
        url = f"{SITE_URL}/model/{m['slug']}/"
        sections = []
        for g in m["groups"]:
            sections.append({**g, "other_models": [x for x in g["models"] if x is not m]})
        counts = defaultdict(int)
        for s in sections:
            counts[s["part"]["filter_group"]] += 1
        filters = [dict(key=k, pl=pl, en=en, count=counts[k]) for k, pl, en in FILTERS if counts[k]]
        cols = [x for x in models if x["brand_id"] == m["brand_id"]]
        matrix = dict(
            cols=cols,
            rows=[dict(code=g["code"], part=g["part"], series_label=g["series_label"],
                       model_slugs={x["slug"] for x in g["models"]}) for g in m["groups"]],
        )
        faq = faq_for(m, conv)
        best = {p["key"]: p["unit_pln"] for p in m["best_by_part"]}
        hepa = f" Filtr HEPA już od {f_pln(best['hepa'])}/szt." if "hepa" in best else ""
        html = tpl.render(
            **{**common, "og_image": f"{SITE_URL}/assets/og/model/{m['slug']}.png",
               "og_alt": f"Części do {m['brand']['name']} {m['name']} – cena za sztukę na CzęściRadar"},
            model=m, sections=sections, filters=filters, matrix=matrix, faq=faq,
            related=[x for x in cols if x is not m][:4], body_class="model",
            page_title=f"Części do {m['brand']['name']} {m['name']} – filtry, szczotki, worki, mopy | Cena za sztukę",
            page_description=(f"Jakie części pasują do {m['brand']['name']} {m['name']}? {m['offer_count']} ofert z Amazon.pl "
                              f"i Amazon.de – porównane po cenie za sztukę.{hepa}"),
            canonical=url, jsonld=jsonld_model(m, faq, url),
        )
        write(DIST / "model" / m["slug"] / "index.html", html)

    # ---- juridiske sider
    legal = [("privacy", "polityka-prywatnosci", "Polityka prywatności", "Jak CzęściRadar traktuje Twoje dane: bez kont, bez śledzenia, bez reklam."),
             ("affiliate", "linki-partnerskie", "Linki partnerskie i cookies", "Jako Partner Amazon zarabiam na kwalifikujących się zakupach. Co to znaczy dla Ciebie."),
             ("contact", "kontakt", "Kontakt", "Napisz do CzęściRadar – błąd w cenie, brakujący model albo pomysł.")]
    if not CONTACT_EMAIL and not DEMO:
        print("ADVARSEL: CONTACT_EMAIL er ikke satt – kontaktside og personvern mangler e-post.", file=sys.stderr)
    for page, slug, title, desc in legal:
        write(DIST / slug / "index.html", env.get_template("legal.html").render(
            **common, legal_page=page, legal_title_pl=title, page_title=f"{title} | {SITE_NAME}", page_description=desc,
            canonical=f"{SITE_URL}/{slug}/", jsonld=None, body_class="legal-page"))

    # ---- 404, sitemap, robots, _headers
    write(DIST / "404.html", env.get_template("404.html").render(
        **common, page_title=f"Nie znaleziono strony | {SITE_NAME}", page_description="Tej strony nie ma, ale części znajdziesz na stronie głównej.",
        canonical=SITE_URL + "/", jsonld=None, body_class="notfound"))
    urls = [("/", "1.0")] + [(f"/model/{m['slug']}/", "0.8") for m in models] + [(f"/{s}/", "0.3") for _, s, _, _ in legal]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, prio in urls:
        sm.append(f"  <url><loc>{SITE_URL}{path}</loc><lastmod>{d['updated']}</lastmod>"
                  f"<changefreq>daily</changefreq><priority>{prio}</priority></url>")
    sm.append("</urlset>")
    # slug-eksport for /api/suggest-model (finnes modellen allerede?)
    write(DIST / "models.json", json.dumps(
        [{"slug": m["slug"], "brand": m["brand"]["name"], "name": m["name"]} for m in models],
        ensure_ascii=False, separators=(",", ":")))
    write(DIST / "sitemap.xml", "\n".join(sm) + "\n")
    if DEMO:  # eksempeldata: hold siden ute av søkemotorer til DEMO_DATA=0
        write(DIST / "robots.txt", "User-agent: *\nDisallow: /\n")
    else:
        write(DIST / "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")
    write(DIST / "_headers",
          "/*\n"
          "  X-Content-Type-Options: nosniff\n"
          "  Referrer-Policy: strict-origin-when-cross-origin\n"
          "  X-Frame-Options: SAMEORIGIN\n"
          "  Strict-Transport-Security: max-age=31536000; includeSubDomains\n"
          "  Permissions-Policy: camera=(), microphone=(), geolocation=(), interest-cohort=()\n"
          "  Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
          "script-src 'self'; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; "
          "form-action 'self'; frame-ancestors 'self'\n"
          "/assets/*\n  Cache-Control: public, max-age=86400\n"
          "/assets/icons/*\n  Cache-Control: public, max-age=604800\n")

    n_files = sum(1 for p in DIST.rglob("*") if p.is_file())
    print(f"OK: {len(models)} modellsider + forside + 404 + sitemap/robots → dist/ ({n_files} filer), "
          f"{total_offers} tilbud, kurs 1 EUR = {conv.eur_pln} PLN, SITE_URL={SITE_URL}")


if __name__ == "__main__":
    main()
