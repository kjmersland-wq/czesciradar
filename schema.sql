-- Kompatybilność części do robotów sprzątających.
-- models <-> compatible_groups (M:N przez model_groups)
-- compatible_groups -> part_types (1:N)    compatible_groups <- offers (1:N)
PRAGMA foreign_keys = ON;

CREATE TABLE brands (
    id          INTEGER PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    accent      TEXT NOT NULL,          -- główny kolor marki (hex)
    accent_soft TEXT NOT NULL,          -- jasne tło (hex)
    tagline_pl  TEXT NOT NULL,
    tagline_en  TEXT NOT NULL
);

CREATE TABLE part_types (
    id           INTEGER PRIMARY KEY,
    key          TEXT NOT NULL UNIQUE,  -- hepa | main_brush | side_brush | dust_bag | mop_pad
    filter_group TEXT NOT NULL,         -- hepa | bag | brush | mop  (przyciski filtrów)
    name_pl      TEXT NOT NULL,
    name_en      TEXT NOT NULL,
    plural_pl    TEXT NOT NULL,
    plural_en    TEXT NOT NULL,
    sort_order   INTEGER NOT NULL
);

CREATE TABLE models (
    id         INTEGER PRIMARY KEY,
    slug       TEXT NOT NULL UNIQUE,
    brand_id   INTEGER NOT NULL REFERENCES brands(id),
    name       TEXT NOT NULL,           -- bez nazwy marki, np. "S8 Pro Ultra"
    year       INTEGER NOT NULL,
    has_dock   INTEGER NOT NULL DEFAULT 0 CHECK (has_dock IN (0, 1)),
    popularity INTEGER NOT NULL DEFAULT 50,
    summary_pl TEXT NOT NULL,
    summary_en TEXT NOT NULL
);

-- Grupa zgodności = zestaw modeli, do których pasuje ta sama część.
CREATE TABLE compatible_groups (
    id            INTEGER PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE,
    part_type_id  INTEGER NOT NULL REFERENCES part_types(id),
    brand_id      INTEGER NOT NULL REFERENCES brands(id),
    series_label  TEXT NOT NULL,        -- np. "S7 / S8"
    note_pl       TEXT NOT NULL DEFAULT '',
    note_en       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE model_groups (
    model_id INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE,
    group_id INTEGER NOT NULL REFERENCES compatible_groups(id) ON DELETE CASCADE,
    PRIMARY KEY (model_id, group_id)
);

CREATE TABLE stores (
    id           INTEGER PRIMARY KEY,
    key          TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('marketplace', 'partner', 'official')),
    country      TEXT NOT NULL,         -- PL | DE
    currency     TEXT NOT NULL CHECK (currency IN ('PLN', 'EUR')),
    color        TEXT NOT NULL,         -- kolor plakietki sklepu
    url_template TEXT NOT NULL          -- {q} = zapytanie URL-encoded
);

CREATE TABLE offers (
    id           INTEGER PRIMARY KEY,
    group_id     INTEGER NOT NULL REFERENCES compatible_groups(id) ON DELETE CASCADE,
    store_id     INTEGER NOT NULL REFERENCES stores(id),
    title        TEXT NOT NULL,         -- tytuł oferty; z niego parser.py liczy ilość sztuk
    price        REAL NOT NULL CHECK (price > 0),   -- cena całego zestawu w walucie sklepu
    currency     TEXT NOT NULL CHECK (currency IN ('PLN', 'EUR')),
    is_original  INTEGER NOT NULL CHECK (is_original IN (0, 1)),
    declared_qty INTEGER,               -- kontrola jakości: ilość, jakiej oczekujemy od parsera
    url          TEXT,                  -- NULL => budowany z url_template sklepu
    updated_at   TEXT NOT NULL          -- ISO date
);

CREATE INDEX idx_offers_group      ON offers(group_id);
CREATE INDEX idx_model_groups_grp  ON model_groups(group_id);
CREATE INDEX idx_models_brand      ON models(brand_id);
