#!/usr/bin/env python3
"""Importerer ekte tilbud fra CSV til data/parts.db (erstatter eksempeldata).

    python import_offers.py data/offers.csv --replace     # slett gamle tilbud, importer alle
    python import_offers.py data/offers.csv               # legg til/oppdater (samme gruppe+butikk+tittel)
    python import_offers.py data/offers.csv --dry-run     # kun validering + forhåndsvisning av enhetspris

CSV (UTF-8, komma eller semikolon): group_code,store_key,title,price,currency,is_original,url
  group_code  f.eks. RR-HEPA-S   (se kodene i seed.py / tabellen compatible_groups)
  store_key   amazon_pl | amazon_de | allegro | ceneo | official_roborock | ...
  price       totalpris for hele pakken (komma eller punktum)
  currency    PLN | EUR      is_original  1/0 (eller tak/nie, yes/no)
  url         valgfri direkte lenke; tom = søkelenke bygges av build.py
Antall stykk beregnes av parser.py fra tittelen – ingenting å fylle ut selv.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from parser import CurrencyConverter, parse_pack, unit_price

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "parts.db"
TRUE = {"1", "true", "yes", "tak", "y", "t"}
FALSE = {"0", "false", "no", "nie", "n", "f", ""}


def read_rows(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;")
    return list(csv.DictReader(text.splitlines(), dialect=dialect))


def validate(row: dict, groups: set, stores: set, n: int) -> tuple[dict | None, str | None]:
    try:
        price = Decimal(str(row["price"]).strip().replace(" ", "").replace(",", "."))
    except (InvalidOperation, KeyError):
        return None, f"rad {n}: ugyldig price"
    cur = (row.get("currency") or "").strip().upper()
    orig = (row.get("is_original") or "").strip().lower()
    title = (row.get("title") or "").strip()
    errs = []
    if (row.get("group_code") or "").strip() not in groups:
        errs.append(f"ukjent group_code {row.get('group_code')!r}")
    if (row.get("store_key") or "").strip() not in stores:
        errs.append(f"ukjent store_key {row.get('store_key')!r}")
    if price <= 0:
        errs.append("price må være > 0")
    if cur not in ("PLN", "EUR"):
        errs.append("currency må være PLN eller EUR")
    if orig not in TRUE | FALSE:
        errs.append("is_original må være 1/0")
    if len(title) < 8:
        errs.append("title er for kort")
    url = (row.get("url") or "").strip()
    if url and not url.startswith("https://"):
        errs.append("url må starte med https://")
    if errs:
        return None, f"rad {n}: " + "; ".join(errs)
    return dict(group=row["group_code"].strip(), store=row["store_key"].strip(), title=title, price=float(price),
                currency=cur, original=int(orig in TRUE), url=url or None), None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--replace", action="store_true", help="slett alle eksisterende tilbud først")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    if not DB.exists():
        import seed
        seed.build()
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys = ON")
    gid = {r[0]: r[1] for r in con.execute("SELECT code,id FROM compatible_groups")}
    gpart = {r[0]: r[1] for r in con.execute("SELECT id,part_type_id FROM compatible_groups")}
    sid = {r[0]: r[1] for r in con.execute("SELECT key,id FROM stores")}
    sinfo = {r[0]: r[1:] for r in con.execute("SELECT id,name,country FROM stores")}
    good, bad = [], []
    for n, row in enumerate(read_rows(a.csv), start=2):
        ok, err = validate(row, set(gid), set(sid), n)
        (good if ok else bad).append(ok or err)
    conv = CurrencyConverter.from_env()
    for o in good[:8]:
        q = parse_pack(o["title"]).qty
        print(f"  {o['group']:12} {q:>3} stk  {unit_price(o['price'], q):>8} {o['currency']}/stk  ≈ {conv.unit_price_pln(o['price'], o['currency'], q)} PLN  {o['title'][:55]}")
    print(f"{len(good)} gyldige rader, {len(bad)} feil")
    for e in bad:
        print("  FEIL", e, file=sys.stderr)
    if bad:
        return 1  # importer aldri halvveis
    if a.dry_run:
        return 0
    today = date.today().isoformat()
    if a.replace:
        con.execute("DELETE FROM offers")
    for o in good:
        qty = parse_pack(o["title"]).qty
        g, s = gid[o["group"]], sid[o["store"]]
        upi = float(unit_price(o["price"], qty))
        upl = float(conv.unit_price_pln(o["price"], o["currency"], qty))
        hit = con.execute("SELECT id FROM offers WHERE compatible_group_id=? AND store_id=? AND title=?", (g, s, o["title"])).fetchone()
        vals = (o["price"], o["currency"], qty, upi, upl, o["original"], o["url"], today)
        if hit:
            con.execute("UPDATE offers SET total_price=?,currency=?,pack_quantity=?,unit_price=?,unit_price_pln=?,is_original=?,affiliate_url=?,last_updated=?,source='csv' WHERE id=?", (*vals, hit[0]))
        else:
            con.execute("INSERT INTO offers(compatible_group_id,part_type_id,store_id,store_name,country,title,total_price,currency,pack_quantity,unit_price,unit_price_pln,is_original,affiliate_url,last_updated,source) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'csv')", (g, gpart[g], s, sinfo[s][0], sinfo[s][1], o["title"], *vals))
    con.commit()
    left = [r[0] for r in con.execute("SELECT code FROM compatible_groups WHERE id NOT IN (SELECT compatible_group_id FROM offers)")]
    con.close()
    print(f"Importert {len(good)} tilbud → data/parts.db")
    if left:
        print("MERK: grupper uten tilbud (vises tomt/ikke i bygget): " + ", ".join(left))
    return 0


if __name__ == "__main__":
    sys.exit(main())
