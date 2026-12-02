"""Minimal .env-leser (ingen eksterne pakker).

* Overstyrer aldri variabler som allerede er satt (CI/Cloudflare vinner over .env).
* ``exclude_prefixes`` lar build.py ignorere OWNER_* slik at personlige data
  aldri kommer i nærheten av nettsiden.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


try:  # python-dotenv er valgfri; uten den brukes den innebygde parseren
    from dotenv import dotenv_values as _dotenv_values
except ImportError:  # pragma: no cover
    _dotenv_values = None


def parse_env(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        if key:
            out[key] = val
    return out


def load_env(path: Path | str | None = None, exclude_prefixes: tuple[str, ...] = ()) -> dict[str, str]:
    path = Path(path) if path else ROOT / ".env"
    if not path.is_file():
        return {}
    loaded = {}
    if _dotenv_values is not None:
        values = {k: v for k, v in _dotenv_values(path).items() if v is not None}
    else:
        values = parse_env(path.read_text(encoding="utf-8"))
    for k, v in values.items():
        if k.startswith(exclude_prefixes) or k in os.environ:
            continue
        os.environ[k] = v
        loaded[k] = v
    return loaded
