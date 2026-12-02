#!/usr/bin/env python3
"""Henter tilbud fra Awin-produktfeed (CSV/XML) og oppdaterer data/parts.db.

    python fetch_prices.py                # bruker AWIN_FEED_URL (env/.env); uten URL: hopper over (exit 0)
    python fetch_prices.py --sample       # data/sample_feed.csv (demo, ingen nettverk)
    python fetch_prices.py --file x.csv   # lokal feedfil
    python fetch_prices.py --dry-run      # vis hva som ville blitt lagret

Hver feedrad kobles til en modell (merke + modellnavn i produktnavnet) og en deletype
(nøkkelord), og lagres på modellens kompatible gruppe. Antall stykk beregnes av parser.py.
Rader som ikke matcher noe, har ugyldig pris/valuta eller ikke-https-lenke hoppes over.
Tilbud med source='awin' som ikke er i siste feed, slettes (utdaterte priser).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import os
import re
import sqlite3
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from envfile import load_env
from parser import CurrencyConverter, parse_pack, unit_price

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "parts.db"
SAMPLE = ROOT / "data" / "sample_feed.csv"
MAX_BYTES = 80 * 1024 * 1024

PART_KEYWORDS = [  # rekkefølgen er viktig: mest spesifikk først
    ("side_brush", r"boczn|side ?brush|seitenb"),
    ("main_brush", r"glown|main ?brush|hauptb|rolk"),
    ("mop_pad", r"\bmop|nakladk|sciereczk|\bpad"),
    ("dust_bag", r"worek|worki|dust ?bag|staubbeutel|\bbag"),
    ("hepa", r"hepa|filtr|filter"),
]
ORIGINAL_RE = re.compile(r"orygina|original|\boem\b", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower().replace("ł", "l"))
    return re.sub(r"[^a-z0-9+]+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", norm(s)).strip("_") or "x"


def download(url: str) -> bytes:
    if not url.lower().startswith("https://"):
        raise ValueError("AWIN_FEED_URL må starte med https://")
    req = urllib.request.Request(url, headers={"User-Agent": "CzesciRadar/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 (https håndhevet over)
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("feeden er for stor")
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def read_feed(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig", errors="replace")
    if text.lstrip().startswith("<"):
        root = ET.fromstring(raw)
        items = root.iter("product") if root.tag != "product" else [root]
        return [{c.tag: (c.text or "").strip() for c in it.iter() if c is not it and len(c) == 0} for it in items]
    head = text.splitlines()[0] if text else ""
    delim = max(",;\t|", key=head.count)
    return list(csv.DictReader(io.StringIO(text), delimiter=delim))


def pick(row: dict, *names: str) -> str:
    low = {k.lower().strip(): (v or "").strip() for k, v in row.items() if k}
    for n in names:
        if low.get(n):
            return low[n]
    return ""


def detect_part(text: str) -> str | None:
    t = norm(text)
    return next((slug for slug, rx in PART_KEYWORDS if re.search(rx, t)), None)


class Catalog:
    def __init__(self, con: sqlite3.Connection):
        self.parts = {r[0]: r[1] for r in con.execute("SELECT slug,id FROM part_types")}
        self.models = []  # (alias, model_id): fullt navn og navn uten "Robot Vacuum"/"Roomba"
        for mid, name in con.execute("SELECT id,model_name FROM models"):
            n = norm(name)
            for alias in {n, re.sub(r"^(robot vacuum|roomba) ", "", n)}:
                self.models.append((alias, mid))
        self.models.sort(key=lambda m: -len(m[0]))  # "s8 pro ultra" før "s8"
        self.groups: dict[tuple[int, int], int] = {}
        for mid, gid, pid in con.execute("""SELECT mc.model_id, g.id, g.part_type_id FROM model_compatibility mc
                                            JOIN compatible_groups g ON g.id = mc.compatible_group_id"""):
            self.groups.setdefault((mid, pid), gid)

    def match(self, name: str, brand_hint: str = "") -> tuple[int, int, int] | None:
        """-> (group_id, part_type_id, model_id) eller None."""
        part = detect_part(name)
        if not part:
            return None
        t = f" {norm(name)} "
        for short, mid in self.models:
            if f" {short} " in t:
                gid = self.groups.get((mid, self.parts[part]))
                if gid:
                    return gid, self.parts[part], mid
        return None


def ensure_store(con: sqlite3.Connection, merchant: str, country: str, currency: str) -> tuple[int, str]:
    key = "awin_" + slugify(merchant)[:40]
    row = con.execute("SELECT id,name FROM stores WHERE key=?", (key,)).fetchone()
    if row:
        return row
    cur = con.execute("INSERT INTO stores(key,name,kind,country,currency,color,url_template) VALUES(?,?,?,?,?,?,?)",
                      (key, merchant, "partner", country, currency, "#10b981", ""))
    return cur.lastrowid, merchant


def run(rows: list[dict], con: sqlite3.Connection, conv: CurrencyConverter, dry: bool = False) -> dict:
    cat, today = Catalog(con), date.today().isoformat()
    stats = {"rows": len(rows), "saved": 0, "skipped": 0}
    seen: set[tuple] = set()
    for row in rows:
        name = pick(row, "product_name", "name", "title")
        brand = pick(row, "brand_name", "brand")
        link = pick(row, "aw_deep_link", "deep_link", "merchant_deep_link", "url", "link")
        merchant = pick(row, "merchant_name", "merchant", "store") or "Awin"
        cur = (pick(row, "currency") or "PLN").upper()
        try:
            price = Decimal(pick(row, "search_price", "price", "store_price").replace(" ", "").replace(",", "."))
        except InvalidOperation:
            price = Decimal(0)
        hit = cat.match(f"{name}", brand)
        if not hit or price <= 0 or cur not in ("PLN", "EUR") or not link.lower().startswith("https://") or len(name) < 8:
            stats["skipped"] += 1
            continue
        gid, pid, _ = hit
        qty = parse_pack(name).qty
        sid, sname = ensure_store(con, merchant, "DE" if cur == "EUR" else "PL", cur) if not dry else (0, merchant)
        is_orig = int(bool(ORIGINAL_RE.search(f"{name} {brand} {pick(row, 'description')}")))
        key = (gid, sid, name)
        if key in seen:
            continue
        seen.add(key)
        stats["saved"] += 1
        if dry:
            print(f"  {name[:60]:60} {price} {cur} ×{qty} → {conv.unit_price_pln(price, cur, qty)} zł/szt.")
            continue
        vals = (pid, sname, "DE" if cur == "EUR" else "PL", float(price), cur, qty, float(unit_price(price, qty)),
                float(conv.unit_price_pln(price, cur, qty)), is_orig, link, today)
        old = con.execute("SELECT id FROM offers WHERE compatible_group_id=? AND store_id=? AND title=?", (gid, sid, name)).fetchone()
        if old:
            con.execute("UPDATE offers SET part_type_id=?,store_name=?,country=?,total_price=?,currency=?,pack_quantity=?,unit_price=?,"
                        "unit_price_pln=?,is_original=?,affiliate_url=?,last_updated=?,source='awin' WHERE id=?", (*vals, old[0]))
        else:
            con.execute("INSERT INTO offers(compatible_group_id,store_id,title,part_type_id,store_name,country,total_price,currency,"
                        "pack_quantity,unit_price,unit_price_pln,is_original,affiliate_url,last_updated,source) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'awin')", (gid, sid, name, *vals))
    if not dry and stats["saved"]:
        stats["pruned"] = con.execute("DELETE FROM offers WHERE source='awin' AND last_updated < ?", (today,)).rowcount
    if not dry:
        con.commit()
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="bruk data/sample_feed.csv")
    ap.add_argument("--file", type=Path, help="lokal feedfil (CSV/XML)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    load_env(ROOT / ".env", exclude_prefixes=("OWNER_",))
    if a.sample:
        raw = SAMPLE.read_bytes()
    elif a.file:
        raw = a.file.read_bytes()
    else:
        url = os.environ.get("AWIN_FEED_URL", "").strip()
        if not url:
            print("AWIN_FEED_URL er ikke satt – hopper over henting (bruker eksisterende data/parts.db).")
            return 0
        try:
            raw = download(url)
        except Exception as exc:  # feil i feeden skal ikke stoppe nattbygget
            print(f"ADVARSEL: kunne ikke hente feed ({type(exc).__name__}); beholder eksisterende data.", file=sys.stderr)
            return 0
    if not DB.exists():
        import seed
        seed.build()
    rows = read_feed(raw)
    con = sqlite3.connect(DB)
    try:
        stats = run(rows, con, CurrencyConverter.from_env(), a.dry_run)
    finally:
        con.close()
    print("fetch_prices:", ", ".join(f"{k}={v}" for k, v in stats.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
