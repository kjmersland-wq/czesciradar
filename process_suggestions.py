#!/usr/bin/env python3
"""Behandler modellforslag fra GitHub Issues (label ``model-suggestion`` / ``approved-model``).

Per issue:
  1. parse brand/model fra issue-teksten
  2. kvalitetssjekk (gyldig merke, realistisk modellnavn, ingen lenker/spam/bannord)
  3. finnes modellen allerede?  -> kommenter med lenke og lukk
  4. kompatibilitet: nøkkelord-match mot eksisterende modeller i samme merke
     (S8 -> S8-gruppene, Q Revo -> Q Revo-gruppene), ellers merkets standardgrupper
  5. legg modellen i data/parts.db (+ data/accepted_models.json slik at seed.py kan gjenskape den),
     kommenter og lukk issuet

Kan ikke modellen kobles til noen gruppe (f.eks. Ecovacs, som ikke har deler ennå), får issuet
labelen ``needs-review`` og blir stående åpent. ``approved-model`` hopper over realisme-/bannordsjekken
(du har selv godkjent forslaget), men aldri over merke- og lenkesjekken.

    python process_suggestions.py [--dry-run] [--max 20]
Env: GITHUB_TOKEN, GITHUB_REPO (owner/repo). Uten dem hoppes kjøringen over (exit 0).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from envfile import load_env

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "parts.db"
ACCEPTED = ROOT / "data" / "accepted_models.json"
SITE_URL_DEFAULT = "https://czesciradar.com"

LABEL_AUTO, LABEL_APPROVED = "model-suggestion", "approved-model"
VALID_BRANDS = {"roborock": "Roborock", "dreame": "Dreame", "xiaomi": "Xiaomi", "irobot": "iRobot", "ecovacs": "Ecovacs"}
PROFANITY = {  # kort, bevisst konservativ liste (PL/EN/NO)
    "kurwa", "chuj", "pierdol", "jebac", "jebany", "dupa", "fuck", "shit", "bitch", "cunt", "porn", "sex", "xxx", "casino",
    "viagra", "fitte", "faen", "hore", "nazi",
}
MODEL_RE = re.compile(r"^[^\W_][\w .+\-/]{1,59}$", re.UNICODE)
BAD_RE = re.compile(r"https?:|ftp:|www\.|[<>{}`\\|$;=@]|&#|javascript:|\.(com|pl|net|org|ru|io|de|eu|xyz|info)\b", re.I)


# ------------------------------------------------------------------ tekst
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower().replace("ł", "l"))
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("+", " plus ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s: str) -> list[str]:
    return norm(s).split()


def slugify(brand: str, model: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", norm(f"{brand} {model}")).strip("-")


def strip_prefix(s: str) -> str:
    return re.sub(r"^(robot vacuum|roomba) ", "", norm(s))


# ------------------------------------------------------------------ parsing + validering
def parse_issue(title: str, body: str) -> tuple[str, str]:
    b = re.search(r"^\s*brand:\s*(.+?)\s*$", body or "", re.I | re.M)
    m = re.search(r"^\s*model:\s*(.+?)\s*$", body or "", re.I | re.M)
    if b and m:
        return b.group(1).strip(), re.sub(r"\s+", " ", m.group(1)).strip()
    t = re.match(r"\s*model suggestion:\s*(\S+)\s+(.+)", title or "", re.I)
    return (t.group(1), re.sub(r"\s+", " ", t.group(2)).strip()) if t else ("", "")


def detect_brand(brand: str, model: str) -> tuple[str, str]:
    """'Annet' + 'Xiaomi X10+' -> ('Xiaomi', 'X10+'); gyldig merke gir ingen endring."""
    key = brand.strip().lower()
    if key in VALID_BRANDS:
        name = VALID_BRANDS[key]
    else:
        name = ""
    first = model.split(" ", 1)
    if first and first[0].lower() in VALID_BRANDS and (not name or key in ("annet", "other", "inna")):
        return VALID_BRANDS[first[0].lower()], (first[1] if len(first) > 1 else "")
    if name:
        return name, model
    return ("Annet" if key in ("annet", "other", "inna") else ""), model


def validate(brand: str, model: str, forced: bool = False) -> str | None:
    """Returnerer None hvis OK, ellers en kort begrunnelse (engelsk, vises i kommentaren)."""
    if brand not in VALID_BRANDS.values():
        return "the brand is not one we support yet"
    if not MODEL_RE.match(model) or BAD_RE.search(model):
        return "the model name contains unsupported characters or links"
    if forced:
        return None
    if not re.search(r"[A-Za-z]", model) and not re.search(r"\d", model):
        return "the model name does not look like a real model"
    toks = tokens(model)
    if not toks or len(toks) > 6 or any(len(t) > 18 for t in toks):
        return "the model name does not look like a real model"
    if re.search(r"(.)\1{4,}", model.lower()):
        return "the model name looks like spam"
    if any(t in PROFANITY or any(p in t for p in PROFANITY if len(p) > 4) for t in toks):
        return "the model name looks like spam"
    return None


# ------------------------------------------------------------------ database
def find_existing(con: sqlite3.Connection, brand: str, model: str):
    target = strip_prefix(model)
    for slug, name in con.execute("SELECT slug, model_name FROM models WHERE brand = ?", (brand,)):
        if strip_prefix(name) == target:
            return slug
    return None


def match_groups(con: sqlite3.Connection, brand: str, model: str):
    """-> (kilde-modell-rad | None, [group_ids], hvordan). Nøkkelord først, ellers merkets standardmodell."""
    new = set(tokens(strip_prefix(model)))
    best, best_score = None, 0
    cands = con.execute("SELECT id, model_name, series, has_dock, popularity FROM models WHERE brand=? ORDER BY popularity DESC", (brand,)).fetchall()
    for row in cands:
        ex = set(tokens(strip_prefix(row[1])))
        if ex and ex <= new:                       # alle ord i den eksisterende modellen finnes i den nye
            score = sum(len(t) for t in ex)
            if score > best_score:
                best, best_score = row, score
    how = "keyword"
    if best is None and cands:
        best, how = cands[0], "brand-default"       # mest populære modell = merkets standardgruppe
    if best is None:
        return None, [], "none"
    gids = [r[0] for r in con.execute("SELECT compatible_group_id FROM model_compatibility WHERE model_id=?", (best[0],))]
    return best, gids, how


def add_model(con: sqlite3.Connection, brand: str, model: str) -> dict | None:
    """Setter inn modellen og kompatibilitetskoblinger. None hvis ingen gruppe kan kobles."""
    src, gids, how = match_groups(con, brand, model)
    if not gids:
        return None
    brand_id = con.execute("SELECT id FROM brands WHERE name=?", (brand,)).fetchone()[0]
    slug = base = slugify(brand, model)
    n = 2
    while con.execute("SELECT 1 FROM models WHERE slug=?", (slug,)).fetchone():
        slug, n = f"{base}-{n}", n + 1
    full = f"{brand} {model}"
    cur = con.execute(
        "INSERT INTO models(brand_id,brand,model_name,slug,series,release_year,has_dock,popularity,summary_pl,summary_en) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (brand_id, brand, model, slug, src[2], 0, src[3], 30,
         f"Robot sprzątający {full}. Sprawdź, które filtry, szczotki, worki i mopy pasują – i ile naprawdę kosztuje jedna sztuka. Zawsze porównaj numer modelu i kod części w ofercie.",
         f"{full} robot vacuum. See which filters, brushes, bags and mop pads fit – and what one piece really costs. Always double-check the model number and part code in the listing."))
    con.executemany("INSERT INTO model_compatibility(model_id, compatible_group_id) VALUES(?,?)", [(cur.lastrowid, g) for g in gids])
    return {"slug": slug, "brand": brand, "model": model, "how": how, "groups": len(gids), "matched": src[1]}


def apply_accepted(con: sqlite3.Connection, path: Path | None = None) -> int:
    """Gjenskaper tidligere godkjente modeller (brukes av seed.py, som bygger databasen på nytt)."""
    path = path or ACCEPTED
    if not path.exists():
        return 0
    n = 0
    for e in json.loads(path.read_text(encoding="utf-8")):
        if not find_existing(con, e["brand"], e["model"]) and add_model(con, e["brand"], e["model"]):
            n += 1
    return n


def remember(entry: dict, path: Path | None = None) -> None:
    path = path or ACCEPTED
    items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not any(i["slug"] == entry["slug"] for i in items):
        items.append({k: entry[k] for k in ("brand", "model", "slug")})
        path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ GitHub
class GitHub:
    def __init__(self, repo: str, token: str):
        self.repo, self.token = repo, token

    def call(self, method: str, path: str, payload: dict | None = None):
        req = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}{path}", method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "czesciradar-process", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (fast https-vert)
            body = r.read()
        return json.loads(body) if body else None

    def issues(self, label: str) -> list[dict]:
        out = self.call("GET", f"/issues?state=open&labels={urllib.parse.quote(label)}&per_page=100") or []
        return [i for i in out if "pull_request" not in i]

    def comment(self, n: int, text: str) -> None:
        self.call("POST", f"/issues/{n}/comments", {"body": text})

    def close(self, n: int, reason: str = "completed") -> None:
        self.call("PATCH", f"/issues/{n}", {"state": "closed", "state_reason": reason})

    def add_label(self, n: int, label: str) -> None:
        self.call("POST", f"/issues/{n}/labels", {"labels": [label]})

    def remove_label(self, n: int, label: str) -> None:
        try:
            self.call("DELETE", f"/issues/{n}/labels/{urllib.parse.quote(label)}")
        except urllib.error.HTTPError:
            pass


# ------------------------------------------------------------------ hovedløp
def process_issue(gh, con: sqlite3.Connection, issue: dict, site: str, forced: bool, dry: bool = False) -> str:
    n = issue["number"]
    raw_brand, raw_model = parse_issue(issue.get("title", ""), issue.get("body", ""))
    brand, model = detect_brand(raw_brand, raw_model)
    why = validate(brand, model, forced) if model else "the suggestion could not be read"
    if why:
        if not dry:
            gh.comment(n, f"Dziękujemy za zgłoszenie! / Thanks for the suggestion! Niestety nie możemy go dodać automatycznie / We could not add it automatically: {why}.")
            gh.close(n, "not_planned")
        return "rejected"
    slug = find_existing(con, brand, model)
    if slug:
        if not dry:
            gh.comment(n, f"Ten model jest już na stronie / This model is already on the site: {site}/model/{slug}/")
            gh.close(n, "completed")
        return "exists"
    if dry:
        src, gids, how = match_groups(con, brand, model)
        return f"would-add ({how}, {len(gids)} groups)" if gids else "needs-review"
    entry = add_model(con, brand, model)
    if entry is None:
        gh.remove_label(n, LABEL_AUTO)
        gh.add_label(n, "needs-review")
        gh.comment(n, f"Model **{brand} {model}** wymaga ręcznej weryfikacji (brak pasujących części w katalogu dla tej marki) / needs manual review: no matching part groups for this brand yet.")
        return "needs-review"
    con.commit()
    remember(entry)
    gh.comment(n, f"Gotowe! / Done! Strona modelu została utworzona / The model page was created: {site}/model/{entry['slug']}/\n\n"
                  f"Połączono z {entry['groups']} grupami części ({'dopasowanie po nazwie: ' + entry['matched'] if entry['how'] == 'keyword' else 'standardowe grupy marki'}). "
                  "Zawsze sprawdź numer modelu i kod części w ofercie. / Linked to "
                  f"{entry['groups']} part groups; always check the model number and part code in the listing. Strona pojawi się po najbliższym buildzie / The page goes live after the next build.")
    gh.close(n, "completed")
    return "added"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max", type=int, default=20, help="maks. antall issues per kjøring (spam-vern)")
    a = ap.parse_args(argv)
    load_env(ROOT / ".env", exclude_prefixes=("OWNER_",))
    token, repo = os.environ.get("GITHUB_TOKEN", "").strip(), os.environ.get("GITHUB_REPO", "").strip()
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        print("GITHUB_TOKEN/GITHUB_REPO ikke satt – hopper over modellforslag.")
        return 0
    if not DB.exists():
        import seed
        seed.build()
    gh, site = GitHub(repo, token), (os.environ.get("SITE_URL") or SITE_URL_DEFAULT).rstrip("/")
    try:
        todo, seen = [], set()
        for label, forced in ((LABEL_APPROVED, True), (LABEL_AUTO, False)):
            for issue in gh.issues(label):
                if issue["number"] not in seen:
                    seen.add(issue["number"])
                    todo.append((issue, forced))
    except Exception as exc:  # nettverks-/API-feil skal ikke stoppe nattbygget
        print(f"ADVARSEL: kunne ikke hente issues ({type(exc).__name__}).", file=sys.stderr)
        return 0
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys = ON")
    counts: dict[str, int] = {}
    try:
        for issue, forced in todo[: a.max]:
            try:
                r = process_issue(gh, con, issue, site, forced, a.dry_run)
            except Exception as exc:
                con.rollback()
                r = f"error ({type(exc).__name__})"
            counts[r.split(" ")[0]] = counts.get(r.split(" ")[0], 0) + 1
            print(f"  #{issue['number']}: {r}")
    finally:
        con.close()
    print("process_suggestions:", ", ".join(f"{k}={v}" for k, v in counts.items()) or "ingen åpne forslag")
    return 0


if __name__ == "__main__":
    sys.exit(main())
