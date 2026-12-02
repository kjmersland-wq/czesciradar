-- CzęściRadar – skjema v2.
-- models <-> compatible_groups (M:N via model_compatibility); compatible_groups -> part_types; offers -> compatible_groups/part_types/stores
PRAGMA foreign_keys = ON;

CREATE TABLE brands (
    id          INTEGER PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    accent      TEXT NOT NULL,
    accent_soft TEXT NOT NULL,
    tagline_pl  TEXT NOT NULL,
    tagline_en  TEXT NOT NULL
);

CREATE TABLE part_types (
    id           INTEGER PRIMARY KEY,
    slug         TEXT NOT NULL UNIQUE,   -- hepa | main_brush | side_brush | dust_bag | mop_pad
    filter_group TEXT NOT NULL,          -- hepa | bag | brush | mop (filterknapper)
    name_pl      TEXT NOT NULL,
    name_en      TEXT NOT NULL,
    plural_pl    TEXT NOT NULL,
    plural_en    TEXT NOT NULL,
    description_pl TEXT NOT NULL DEFAULT '',
    sort_order   INTEGER NOT NULL
);

CREATE TABLE models (
    id           INTEGER PRIMARY KEY,
    brand_id     INTEGER NOT NULL REFERENCES brands(id),
    brand        TEXT NOT NULL,          -- visningsnavn, f.eks. "Roborock"
    model_name   TEXT NOT NULL,          -- f.eks. "S8 Pro Ultra"
    slug         TEXT NOT NULL UNIQUE,
    series       TEXT NOT NULL,          -- f.eks. "S-serien"
    release_year INTEGER NOT NULL,
    has_dock     INTEGER NOT NULL DEFAULT 0 CHECK (has_dock IN (0, 1)),
    popularity   INTEGER NOT NULL DEFAULT 50,
    summary_pl   TEXT NOT NULL,
    summary_en   TEXT NOT NULL
);

-- Gruppe = fysisk del som flere modeller deler. Modeller i samme gruppe deler automatisk alle tilbud.
CREATE TABLE compatible_groups (
    id           INTEGER PRIMARY KEY,
    code         TEXT NOT NULL UNIQUE,
    group_name   TEXT NOT NULL,          -- f.eks. "Filtr HEPA – Roborock S7 / S8"
    part_type_id INTEGER NOT NULL REFERENCES part_types(id),
    brand_id     INTEGER NOT NULL REFERENCES brands(id),
    series_label TEXT NOT NULL,
    note_pl      TEXT NOT NULL DEFAULT '',
    note_en      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE model_compatibility (
    model_id            INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE,
    compatible_group_id INTEGER NOT NULL REFERENCES compatible_groups(id) ON DELETE CASCADE,
    PRIMARY KEY (model_id, compatible_group_id)
);

CREATE TABLE stores (
    id           INTEGER PRIMARY KEY,
    key          TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('marketplace', 'partner', 'official')),
    country      TEXT NOT NULL,
    currency     TEXT NOT NULL CHECK (currency IN ('PLN', 'EUR')),
    color        TEXT NOT NULL,
    url_template TEXT NOT NULL
);

CREATE TABLE offers (
    id                  INTEGER PRIMARY KEY,
    compatible_group_id INTEGER NOT NULL REFERENCES compatible_groups(id) ON DELETE CASCADE,
    part_type_id        INTEGER NOT NULL REFERENCES part_types(id),
    store_id            INTEGER NOT NULL REFERENCES stores(id),
    store_name          TEXT NOT NULL,
    country             TEXT NOT NULL,             -- PL | DE
    title               TEXT NOT NULL,
    total_price         REAL NOT NULL CHECK (total_price > 0),   -- hele pakken, i butikkens valuta
    currency            TEXT NOT NULL CHECK (currency IN ('PLN', 'EUR')),
    pack_quantity       INTEGER NOT NULL DEFAULT 1 CHECK (pack_quantity >= 1),  -- fra parser.py
    unit_price          REAL NOT NULL,             -- total_price / pack_quantity, valutaen over
    unit_price_pln      REAL NOT NULL,             -- samme, omregnet (kurs ved lagring; build.py regner på nytt)
    is_original         INTEGER NOT NULL CHECK (is_original IN (0, 1)),
    affiliate_url       TEXT,                      -- NULL => bygges fra butikkens url_template
    source              TEXT NOT NULL DEFAULT 'seed',   -- seed | csv | awin | ...
    last_updated        TEXT NOT NULL              -- ISO-dato
);

CREATE INDEX idx_offers_group  ON offers(compatible_group_id);
CREATE INDEX idx_offers_source ON offers(source);
CREATE INDEX idx_compat_group  ON model_compatibility(compatible_group_id);
CREATE INDEX idx_models_brand  ON models(brand_id);
