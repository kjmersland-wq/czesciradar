#!/usr/bin/env python3
"""Lokal ewidencja sprzedaży for działalność nierejestrowana (kun din PC).

Leser OWNER_PESEL og OWNER_FULL_NAME fra .env, logger utbetalinger fra
Amazon/Awin/AdSense til private/ewidencja_sprzedazy_2026.csv (ligger i .gitignore),
summerer per kalenderkvartal og varsler når du nærmer deg kvartalsgrensen.

    python accounting_log.py add --date 2026-03-31 --source amazon --amount 42,50
    python accounting_log.py add --date 2026-03-31 --source amazon --amount 12.40 \
           --currency EUR --rate 4.2815 --note "Amazon.de EUR"   # kurs: NBP, dagen før
    python accounting_log.py report            # alle kvartaler i inneværende år
    python accounting_log.py report --year 2026

PESEL vises aldri i klartekst i terminalen (maskeres) og leses aldri av build.py.
Dette er et regnskapshjelpemiddel, ikke skatte- eller juridisk rådgivning.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import stat
import sys
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from envfile import load_env

ROOT = Path(__file__).resolve().parent
DEFAULT_LIMIT = Decimal("10813.50")  # 225 % av minstelønn 4 806 PLN (2026) per kvartal
SOURCES = {"amazon": "Amazon Associates", "awin": "Awin", "adsense": "Google AdSense", "annet": "Annet"}
HEADER = ["lp", "data_przychodu", "zrodlo", "opis", "kwota_oryginalna", "waluta", "kurs_do_PLN", "kwota_PLN"]
WARN_LEVELS = (Decimal("0.75"), Decimal("0.90"), Decimal("1.00"))

CENT = Decimal("0.01")


def money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(v: Decimal) -> str:
    return f"{money(v):,.2f}".replace(",", " ").replace(".", ",") + " zł"


# ---------------------------------------------------------------- PESEL
def pesel_is_valid(p: str) -> bool:
    if not re.fullmatch(r"\d{11}", p or ""):
        return False
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    return (10 - sum(int(d) * w for d, w in zip(p, weights)) % 10) % 10 == int(p[10])


def mask_pesel(p: str) -> str:
    return "*******" + p[-4:] if len(p) == 11 else "(nie satt)"


# ---------------------------------------------------------------- store
def quarter_of(d: date) -> tuple[int, int]:
    return d.year, (d.month - 1) // 3 + 1


@dataclass
class Entry:
    day: date
    source: str
    note: str
    amount: Decimal
    currency: str
    rate: Decimal
    pln: Decimal


def secure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(stat.S_IRWXU)  # 0700
    except OSError:
        pass


def read_entries(path: Path) -> list[Entry]:
    if not path.is_file():
        return []
    rows = []
    with path.open(encoding="utf-8", newline="") as fh:
        data = [ln for ln in fh if not ln.startswith("#")]
    for r in csv.DictReader(data, delimiter=";"):
        rows.append(Entry(date.fromisoformat(r["data_przychodu"]), r["zrodlo"], r["opis"],
                          Decimal(r["kwota_oryginalna"]), r["waluta"], Decimal(r["kurs_do_PLN"]), Decimal(r["kwota_PLN"])))
    return rows


def write_entries(path: Path, entries: list[Entry], owner: str, pesel: str) -> None:
    secure_dir(path.parent)
    entries = sorted(entries, key=lambda e: e.day)
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write(f"# Ewidencja sprzedaży (działalność nierejestrowana) - {owner or 'BRAK IMIENIA'}\n")
        fh.write(f"# PESEL: {pesel or 'BRAK'}\n")
        fh.write("# Plik prywatny - nie wysyłać do repozytorium ani nikomu poza urzędem.\n")
        w = csv.writer(fh, delimiter=";")
        w.writerow(HEADER)
        for i, e in enumerate(entries, 1):
            w.writerow([i, e.day.isoformat(), e.source, e.note, e.amount, e.currency, e.rate, e.pln])
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0600
    except OSError:
        pass


# ---------------------------------------------------------------- logic
def quarter_totals(entries: list[Entry]) -> dict[tuple[int, int], Decimal]:
    totals: dict[tuple[int, int], Decimal] = {}
    for e in entries:
        k = quarter_of(e.day)
        totals[k] = totals.get(k, Decimal(0)) + e.pln
    return dict(sorted(totals.items()))


def assess(total: Decimal, limit: Decimal) -> tuple[str, str]:
    """Returnerer (nivå, melding). Nivå: ok | info | warn | alarm | over."""
    ratio = total / limit
    left = limit - total
    if ratio > 1:
        return "over", (f"LIMIT OVERSKREDET med {fmt(total - limit)}. Ved overskridelse må du normalt registrere "
                        "virksomhet i CEIDG innen 7 dager - sjekk med doradca podatkowy / urząd.")
    if ratio == 1:
        return "alarm", "Du er nøyaktig på grensen - neste utbetaling i kvartalet overskrider den."
    if ratio >= WARN_LEVELS[1]:
        return "alarm", f"Over 90 % av grensen brukt - kun {fmt(left)} igjen dette kvartalet."
    if ratio >= WARN_LEVELS[0]:
        return "warn", f"Over 75 % av grensen brukt - {fmt(left)} igjen dette kvartalet."
    return "ok", f"{fmt(left)} igjen før grensen."


def report(entries: list[Entry], year: int, limit: Decimal, out=sys.stdout) -> dict[tuple[int, int], str]:
    totals = quarter_totals([e for e in entries if e.day.year == year])
    levels = {}
    print(f"\nEwidencja {year} - grense per kvartal: {fmt(limit)}", file=out)
    print("-" * 78, file=out)
    for q in range(1, 5):
        total = totals.get((year, q), Decimal(0))
        level, msg = assess(total, limit)
        levels[(year, q)] = level
        pct = (total / limit * 100).quantize(Decimal("0.1"))
        bar = "#" * min(30, int(pct / Decimal(100) * 30)) + "." * (30 - min(30, int(pct / Decimal(100) * 30)))
        icon = {"ok": "  ", "info": "  ", "warn": "! ", "alarm": "!!", "over": "XX"}[level]
        print(f"{icon} K{q} {year}  {fmt(total):>14}  [{bar}] {pct:>5} %", file=out)
        if total and level != "ok":
            print(f"       -> {msg}", file=out)
    print("-" * 78, file=out)
    print(f"   Sum {year}: {fmt(sum(totals.values(), Decimal(0)))}", file=out)
    return levels


# ---------------------------------------------------------------- CLI
def get_limit() -> Decimal:
    raw = (os.environ.get("QUARTERLY_LIMIT_PLN") or "").replace(",", ".").strip()
    return Decimal(raw) if raw else DEFAULT_LIMIT


def parse_amount(s: str) -> Decimal:
    try:
        v = Decimal(s.replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise SystemExit(f"Ugyldig beløp: {s!r}")
    if v <= 0:
        raise SystemExit("Beløpet må være større enn 0.")
    return v


def cmd_add(a, path: Path, owner: str, pesel: str, limit: Decimal) -> None:
    cur = a.currency.upper()
    amount = parse_amount(a.amount)
    if cur == "PLN":
        rate = Decimal(1)
    elif a.rate:
        rate = parse_amount(a.rate)
    else:
        raise SystemExit("Utbetaling i utenlandsk valuta krever --rate (NBP-kurs, vanligvis siste hverdag før datoen).")
    day = date.fromisoformat(a.date)
    entries = read_entries(path)
    entries.append(Entry(day, SOURCES[a.source], a.note or "", amount, cur, rate, money(amount * rate)))
    write_entries(path, entries, owner, pesel)
    print(f"Lagret: {day} {SOURCES[a.source]} {fmt(money(amount * rate))} -> {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    report(entries, day.year, limit)


def main(argv=None) -> int:
    load_env(ROOT / ".env")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", help="logg en utbetaling")
    add.add_argument("--date", required=True, help="YYYY-MM-DD (dato pengene ble mottatt)")
    add.add_argument("--source", required=True, choices=sorted(SOURCES))
    add.add_argument("--amount", required=True)
    add.add_argument("--currency", default="PLN")
    add.add_argument("--rate", help="kurs til PLN, kreves for EUR m.fl.")
    add.add_argument("--note", default="")
    rep = sub.add_parser("report", help="kvartalssummer og varsler")
    rep.add_argument("--year", type=int, default=date.today().year)
    a = ap.parse_args(argv)

    owner, pesel = os.environ.get("OWNER_FULL_NAME", ""), os.environ.get("OWNER_PESEL", "")
    year = date.fromisoformat(a.date).year if a.cmd == "add" else a.year
    path = ROOT / "private" / f"ewidencja_sprzedazy_{year}.csv"
    if not owner or not pesel:
        print("ADVARSEL: OWNER_FULL_NAME / OWNER_PESEL mangler i .env - fila får tomme felt i toppteksten.", file=sys.stderr)
    elif not pesel_is_valid(pesel):
        print(f"ADVARSEL: PESEL ({mask_pesel(pesel)}) har ugyldig format/kontrollsiffer.", file=sys.stderr)
    else:
        print(f"Eier: {owner}, PESEL {mask_pesel(pesel)}")

    limit = get_limit()
    if a.cmd == "add":
        cmd_add(a, path, owner, pesel, limit)
    else:
        report(read_entries(path), a.year, limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
