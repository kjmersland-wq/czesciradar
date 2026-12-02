#!/usr/bin/env python3
"""Bygger data/parts.db fra schema.sql + dataene under.

    python seed.py            # (re)lager data/parts.db

VIKTIG: tilbudene under er REALISTISKE EKSEMPELDATA for MVP-en (priser og
tittelmønstre ligner markedet, men er ikke hentet live). Lenkene peker til
søkesider hos butikkene (ikke til oppdiktede produktsider). Bytt ut OFFERS med
en ekte feed (Amazon PA-API, Ceneo/Allegro-partnerfeed, CSV) før lansering.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import quote_plus

from parser import CurrencyConverter, parse_pack, unit_price

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "parts.db"
SCHEMA_PATH = ROOT / "schema.sql"

# --------------------------------------------------------------------------
# Brands
# --------------------------------------------------------------------------
BRANDS = [
    # slug, name, accent, accent_soft, tagline_pl, tagline_en
    ("roborock", "Roborock", "#e0383e", "#fdecec",
     "Lidar, mocne ssanie i stacje Ultra", "Lidar navigation, strong suction and Ultra docks"),
    ("dreame", "Dreame", "#12a4b0", "#e3f6f8",
     "Flagowe stacje z gorącym praniem mopów", "Flagship docks with hot-water mop washing"),
    ("xiaomi", "Xiaomi", "#ff6900", "#fff0e5",
     "Przystępne roboty z ekosystemu Mi Home", "Great-value robots from the Mi Home ecosystem"),
    ("irobot", "iRobot", "#3f6fd1", "#e8effc",
     "Roomba: sprawdzone odkurzacze z Clean Base", "Roomba: proven vacuums with Clean Base"),
]

# --------------------------------------------------------------------------
# Part types
# --------------------------------------------------------------------------
PART_TYPES = [
    # key, filter_group, name_pl, name_en, plural_pl, plural_en, order
    ("hepa", "hepa", "Filtr HEPA", "HEPA filter", "Filtry HEPA", "HEPA filters", "Zatrzymuje drobny kurz i alergeny; wymieniaj co 2–3 miesiące.", 1),
    ("dust_bag", "bag", "Worek na kurz", "Dust bag", "Worki na kurz", "Dust bags", "Worek w stacji opróżniającej; wymieniaj, gdy jest pełny (zwykle co 6–8 tygodni).", 2),
    ("main_brush", "brush", "Szczotka główna", "Main brush", "Szczotki główne", "Main brushes", "Główna rolka z gumowymi lamelami, która zbiera brud z podłogi.", 3),
    ("side_brush", "brush", "Szczotka boczna", "Side brush", "Szczotki boczne", "Side brushes", "Trójramienna szczotka zamiatająca brud w stronę szczotki głównej; zużywa się najszybciej.", 4),
    ("mop_pad", "mop", "Nakładka mop", "Mop pad", "Nakładki mop", "Mop pads", "Mikrofibrowa nakładka do mycia podłóg; pierz lub wymieniaj regularnie.", 5),
]

# --------------------------------------------------------------------------
# Models (16)
# --------------------------------------------------------------------------
MODELS = [
    # slug, brand, name, series, year, has_dock, popularity
    ("roborock-s8-pro-ultra", "roborock", "S8 Pro Ultra", "S-serien", 2023, 1, 98),
    ("roborock-s8", "roborock", "S8", "S-serien", 2023, 0, 90),
    ("roborock-s7-maxv-ultra", "roborock", "S7 MaxV Ultra", "S-serien", 2022, 1, 86),
    ("roborock-s7", "roborock", "S7", "S-serien", 2021, 0, 84),
    ("roborock-q-revo", "roborock", "Q Revo", "Q-serien", 2023, 1, 92),
    ("roborock-q7-max", "roborock", "Q7 Max", "Q-serien", 2022, 0, 88),
    ("roborock-q5-pro", "roborock", "Q5 Pro", "Q-serien", 2023, 0, 75),
    ("dreame-l20-ultra", "dreame", "L20 Ultra", "L-serien", 2024, 1, 94),
    ("dreame-l10s-ultra", "dreame", "L10s Ultra", "L-serien", 2022, 1, 91),
    ("dreame-x40-ultra", "dreame", "X40 Ultra", "X-serien", 2024, 1, 89),
    ("dreame-d10-plus", "dreame", "D10 Plus", "D-serien", 2022, 1, 72),
    ("xiaomi-robot-vacuum-x10-plus", "xiaomi", "Robot Vacuum X10+", "X-serien", 2022, 1, 87),
    ("xiaomi-robot-vacuum-x20-plus", "xiaomi", "Robot Vacuum X20+", "X-serien", 2024, 1, 80),
    ("xiaomi-robot-vacuum-s10-plus", "xiaomi", "Robot Vacuum S10+", "S-serien", 2023, 1, 78),
    ("xiaomi-robot-vacuum-e10", "xiaomi", "Robot Vacuum E10", "E-serien", 2022, 0, 68),
    ("irobot-roomba-j7-plus", "irobot", "Roomba j7+", "j-serien", 2021, 1, 85),
    ("irobot-roomba-i7-plus", "irobot", "Roomba i7+", "i-serien", 2019, 1, 79),
    ("irobot-roomba-combo-j9-plus", "irobot", "Roomba Combo j9+", "j-serien", 2023, 1, 70),
]

# --------------------------------------------------------------------------
# Compatibility groups: one group = one physical part shared by several models
# --------------------------------------------------------------------------
RR_S = ["roborock-s7", "roborock-s7-maxv-ultra", "roborock-s8", "roborock-s8-pro-ultra"]
RR_Q = ["roborock-q5-pro", "roborock-q7-max", "roborock-q-revo"]
DR_LX = ["dreame-l10s-ultra", "dreame-l20-ultra", "dreame-x40-ultra"]
XI_X = ["xiaomi-robot-vacuum-x10-plus", "xiaomi-robot-vacuum-x20-plus"]
XI_S = ["xiaomi-robot-vacuum-s10-plus", "xiaomi-robot-vacuum-e10"]
XI_ALL = XI_X + XI_S
XI_DOCK = XI_X + ["xiaomi-robot-vacuum-s10-plus"]
IR_J = ["irobot-roomba-j7-plus", "irobot-roomba-combo-j9-plus"]
IR_I = ["irobot-roomba-i7-plus"]

GROUPS = [
    # code, part_key, brand, series_label, models, note_pl, note_en
    ("RR-HEPA-S", "hepa", "roborock", "S7 / S8", RR_S,
     "Ten sam filtr w serii S7, S7 MaxV Ultra, S8 i S8 Pro Ultra.",
     "The same filter fits the S7, S7 MaxV Ultra, S8 and S8 Pro Ultra."),
    ("RR-HEPA-Q", "hepa", "roborock", "Q5 Pro / Q7 / Q Revo", RR_Q,
     "Filtr serii Q – nie pasuje do S7/S8.", "Q-series filter – does not fit S7/S8."),
    ("RR-MAIN-S", "main_brush", "roborock", "S7 / S8", RR_S,
     "Gumowa szczotka główna serii S.", "Rubber main brush for the S series."),
    ("RR-MAIN-Q", "main_brush", "roborock", "Q5 Pro / Q7 / Q Revo", RR_Q,
     "Szczotka główna serii Q.", "Main brush for the Q series."),
    ("RR-SIDE-ALL", "side_brush", "roborock", "S7 / S8 / Q5 Pro / Q7 / Q Revo", RR_S + RR_Q,
     "Jedna szczotka boczna pasuje do wszystkich siedmiu modeli.",
     "One side brush fits all seven models."),
    ("RR-BAG-S", "dust_bag", "roborock", "S7 MaxV Ultra / S8 Pro Ultra", ["roborock-s7-maxv-ultra", "roborock-s8-pro-ultra"],
     "Worki do stacji Auto-Empty dock.", "Bags for the Auto-Empty dock."),
    ("RR-BAG-Q", "dust_bag", "roborock", "Q Revo", ["roborock-q-revo"],
     "Worki do stacji Q Revo.", "Bags for the Q Revo dock."),
    ("RR-MOP-S", "mop_pad", "roborock", "S7 / S8", RR_S,
     "Nakładki mopujące serii S (wibrujący mop).", "Mop pads for the S series (vibrating mop)."),
    ("RR-MOP-Q", "mop_pad", "roborock", "Q5 Pro / Q7 / Q Revo", RR_Q,
     "Nakładki mopujące serii Q.", "Mop pads for the Q series."),

    ("DR-HEPA-LX", "hepa", "dreame", "L10s / L20 / X40 Ultra", DR_LX,
     "Wspólny filtr HEPA flagowych modeli Ultra.", "Shared HEPA filter across the Ultra flagships."),
    ("DR-HEPA-D", "hepa", "dreame", "D10 Plus", ["dreame-d10-plus"], "", ""),
    ("DR-MAIN-LX", "main_brush", "dreame", "L10s / L20 / X40 Ultra", DR_LX,
     "Szczotka główna z gumowymi lamelami.", "Main brush with rubber blades."),
    ("DR-MAIN-D", "main_brush", "dreame", "D10 Plus", ["dreame-d10-plus"], "", ""),
    ("DR-SIDE-ALL", "side_brush", "dreame", "L10s / L20 / X40 / D10 Plus", DR_LX + ["dreame-d10-plus"],
     "Szczotka boczna pasuje do wszystkich modeli Dreame z tej listy.",
     "The side brush fits every Dreame model on this site."),
    ("DR-BAG-L", "dust_bag", "dreame", "L10s Ultra / L20 Ultra", ["dreame-l10s-ultra", "dreame-l20-ultra"],
     "L10s Ultra i L20 Ultra dzielą worki do stacji.", "L10s Ultra and L20 Ultra share dock bags."),
    ("DR-BAG-X", "dust_bag", "dreame", "X40 Ultra", ["dreame-x40-ultra"], "", ""),
    ("DR-BAG-D", "dust_bag", "dreame", "D10 Plus", ["dreame-d10-plus"], "", ""),
    ("DR-MOP-L", "mop_pad", "dreame", "L10s / L20 Ultra", ["dreame-l10s-ultra", "dreame-l20-ultra"],
     "Okrągłe mopy mikrofibrowe.", "Round microfibre mops."),
    ("DR-MOP-X", "mop_pad", "dreame", "X40 Ultra", ["dreame-x40-ultra"], "", ""),
    ("DR-MOP-D", "mop_pad", "dreame", "D10 Plus", ["dreame-d10-plus"], "", ""),

    ("XI-HEPA-X", "hepa", "xiaomi", "X10+ / X20+", XI_X, "", ""),
    ("XI-HEPA-S", "hepa", "xiaomi", "S10+ / E10", XI_S, "", ""),
    ("XI-MAIN-X", "main_brush", "xiaomi", "X10+ / X20+", XI_X, "", ""),
    ("XI-MAIN-S", "main_brush", "xiaomi", "S10+ / E10", XI_S, "", ""),
    ("XI-SIDE-ALL", "side_brush", "xiaomi", "X10+ / X20+ / S10+ / E10", XI_ALL,
     "Szczotka boczna wspólna dla czterech modeli.", "Side brush shared by all four models."),
    ("XI-BAG-ALL", "dust_bag", "xiaomi", "X10+ / S10+ / X20+", XI_DOCK,
     "Worki do stacji pasują do wszystkich trzech modeli.", "Dock bags fit all three models."),
    ("XI-MOP-X", "mop_pad", "xiaomi", "X10+ / X20+", XI_X, "", ""),
    ("XI-MOP-S", "mop_pad", "xiaomi", "S10+ / E10", XI_S, "", ""),

    ("IR-HEPA-J", "hepa", "irobot", "j7+ / Combo j9+", IR_J, "", ""),
    ("IR-HEPA-I", "hepa", "irobot", "i7+", IR_I, "", ""),
    ("IR-MAIN-J", "main_brush", "irobot", "j7+ / Combo j9+", IR_J,
     "Zestaw dwóch gumowych szczotek (multi-surface).", "Set of two rubber multi-surface brushes."),
    ("IR-MAIN-I", "main_brush", "irobot", "i7+", IR_I,
     "Zestaw dwóch szczotek serii i.", "Set of two i-series brushes."),
    ("IR-SIDE-ALL", "side_brush", "irobot", "j7+ / Combo j9+ / i7+", IR_J + IR_I,
     "Trójramienna szczotka boczna pasuje do całej listy.",
     "The 3-arm side brush fits the whole list."),
    ("IR-BAG-ALL", "dust_bag", "irobot", "Clean Base: j7+ / Combo j9+ / i7+", IR_J + IR_I,
     "Worki Clean Base są wspólne dla serii i oraz j.", "Clean Base bags are shared by the i and j series."),
]

# --------------------------------------------------------------------------
# Stores
# --------------------------------------------------------------------------
STORES = [
    # key, name, kind, country, currency, color, url_template
    ("amazon_pl", "Amazon.pl", "marketplace", "PL", "PLN", "#232f3e", "https://www.amazon.pl/s?k={q}"),
    ("amazon_de", "Amazon.de", "marketplace", "DE", "EUR", "#146eb4", "https://www.amazon.de/s?k={q}"),
    ("allegro", "Allegro", "marketplace", "PL", "PLN", "#ff5a00", "https://allegro.pl/listing?string={q}"),
    ("ceneo", "Ceneo · sklepy partnerskie", "partner", "PL", "PLN", "#00a6a6", "https://www.ceneo.pl/;szukaj-{q}"),
    ("official_roborock", "Roborock · sklep oficjalny", "official", "PL", "PLN", "#e0383e", "https://www.roborock.com/"),
    ("official_dreame", "Dreame · sklep oficjalny", "official", "PL", "PLN", "#12a4b0", "https://www.dreametech.com/"),
    ("official_xiaomi", "Mi Store · sklep oficjalny", "official", "PL", "PLN", "#ff6900", "https://www.mi.com/pl/"),
    ("official_irobot", "iRobot · sklep oficjalny", "official", "PL", "PLN", "#3f6fd1", "https://www.irobot.pl/"),
]

# --------------------------------------------------------------------------
# Offers: (group, store, title, price, currency, is_original, expected_qty)
# expected_qty is verified against parser.py by tests/ and build.py.
# --------------------------------------------------------------------------
PL, DE, AL, CE = "amazon_pl", "amazon_de", "allegro", "ceneo"
OR, RE = 1, 0

OFFERS = [
    # ------------------------------ Roborock ------------------------------
    ("RR-HEPA-S", PL, "Roborock oryginalny filtr HEPA do S7 / S8 / S8 Pro Ultra, 2 szt.", 79.99, "PLN", OR, 2),
    ("RR-HEPA-S", PL, "Zestaw 4x Filtr HEPA zamiennik do Roborock S8 S7 MaxV Ultra", 49.99, "PLN", RE, 4),
    ("RR-HEPA-S", DE, "6er Pack HEPA Filter für Roborock S7 S8 Pro Ultra Ersatzfilter", 12.99, "EUR", RE, 6),
    ("RR-HEPA-S", AL, "Filtr HEPA Roborock S8 S7 MaxV 8 szt. zamiennik", 79.90, "PLN", RE, 8),
    ("RR-HEPA-S", "official_roborock", "Filtr HEPA Roborock S8 Pro Ultra (1 szt.) – oryginał", 59.00, "PLN", OR, 1),
    ("RR-HEPA-Q", PL, "Zestaw 4 szt. filtrów HEPA do Roborock Q Revo / Q7 Max", 44.99, "PLN", RE, 4),
    ("RR-HEPA-Q", DE, "Roborock Original HEPA-Filter Q Revo Q7 Max, 2 Stück", 17.99, "EUR", OR, 2),
    ("RR-HEPA-Q", CE, "Filtr HEPA Roborock Q7 Max oryginalny zestaw 2", 69.00, "PLN", OR, 2),
    ("RR-MAIN-S", "official_roborock", "Główna szczotka gumowa Roborock S8 Pro Ultra / S7 MaxV Ultra (oryginał)", 139.00, "PLN", OR, 1),
    ("RR-MAIN-S", PL, "Szczotka główna do Roborock S7 S8 zamiennik gumowa", 69.99, "PLN", RE, 1),
    ("RR-MAIN-S", DE, "Hauptbürste Ersatz für Roborock S8 S7 MaxV Ultra, 2er Pack", 21.99, "EUR", RE, 2),
    ("RR-MAIN-S", AL, "Zestaw 2 szczotki główne Roborock S7 S8 zamiennik", 89.00, "PLN", RE, 2),
    ("RR-MAIN-Q", PL, "Szczotka główna Roborock Q7 Max / Q Revo zamiennik", 59.99, "PLN", RE, 1),
    ("RR-MAIN-Q", DE, "Roborock Original Hauptbürste Q Revo Q7 Max", 24.99, "EUR", OR, 1),
    ("RR-MAIN-Q", AL, "Szczotka główna Q Revo Q7 Max 2 sztuki", 99.00, "PLN", RE, 2),
    ("RR-SIDE-ALL", PL, "Roborock oryginalna szczotka boczna S7 S8 Q7 Q Revo, 2 szt.", 49.99, "PLN", OR, 2),
    ("RR-SIDE-ALL", PL, "6 szt. Szczotka boczna do Roborock S8 S7 Q7 Max Q Revo", 39.99, "PLN", RE, 6),
    ("RR-SIDE-ALL", DE, "4er Pack Seitenbürsten für Roborock S7 S8 Q7 Max Q Revo", 9.99, "EUR", RE, 4),
    ("RR-SIDE-ALL", AL, "Zestaw 8x szczotka boczna Roborock S8 S7 Q7", 54.90, "PLN", RE, 8),
    ("RR-SIDE-ALL", "official_roborock", "Szczotka boczna Roborock (oryginał) 1 szt.", 34.00, "PLN", OR, 1),
    ("RR-BAG-S", PL, "Roborock oryginalne worki na kurz do stacji S8 Pro Ultra / S7 MaxV Ultra, 3 szt.", 89.99, "PLN", OR, 3),
    ("RR-BAG-S", PL, "6 szt. Worki na kurz do Roborock S8 Pro Ultra S7 MaxV Ultra", 59.99, "PLN", RE, 6),
    ("RR-BAG-S", DE, "10er Pack Staubbeutel für Roborock S8 Pro Ultra S7 MaxV Ultra", 19.99, "EUR", RE, 10),
    ("RR-BAG-S", AL, "Worki do stacji Roborock S8 Pro Ultra 12 sztuk", 89.90, "PLN", RE, 12),
    ("RR-BAG-S", CE, "Roborock worki do stacji opróżniającej 3 szt. oryginał", 94.00, "PLN", OR, 3),
    ("RR-BAG-Q", PL, "Zestaw 6 worków do Roborock Q Revo stacja", 54.99, "PLN", RE, 6),
    ("RR-BAG-Q", DE, "Staubbeutel Roborock Q Revo 8 Stück", 17.49, "EUR", RE, 8),
    ("RR-BAG-Q", "official_roborock", "Worki na kurz Roborock Q Revo (3 szt.)", 79.00, "PLN", OR, 3),
    ("RR-MOP-S", PL, "Roborock oryginalne nakładki mop do S8 / S7 MaxV Ultra, 2 szt.", 79.99, "PLN", OR, 2),
    ("RR-MOP-S", DE, "6er Pack Mopptücher Mikrofaser für Roborock S8 S7 MaxV", 14.99, "EUR", RE, 6),
    ("RR-MOP-S", AL, "Moppy mikrofibra Roborock S8 S7 MaxV 4 sztuki zamiennik", 39.90, "PLN", RE, 4),
    ("RR-MOP-Q", PL, "Zestaw 6x Mop mikrofibra do Roborock Q Revo Q7 Max", 49.99, "PLN", RE, 6),
    ("RR-MOP-Q", AL, "Roborock Q Revo Mop oryginał 2 szt.", 69.00, "PLN", OR, 2),

    # ------------------------------- Dreame -------------------------------
    ("DR-HEPA-LX", PL, "Zestaw 4x Filtr HEPA do Dreame L20 Ultra L10s Ultra X40 Ultra", 52.99, "PLN", RE, 4),
    ("DR-HEPA-LX", DE, "Dreame Original HEPA-Filter L10s Ultra L20 Ultra X40, 2er Pack", 19.99, "EUR", OR, 2),
    ("DR-HEPA-LX", AL, "Filtr HEPA Dreame L20 Ultra / L10s Ultra 6 szt.", 49.90, "PLN", RE, 6),
    ("DR-HEPA-LX", "official_dreame", "Filtr HEPA Dreame L20 Ultra – oryginał, 2 szt.", 79.00, "PLN", OR, 2),
    ("DR-HEPA-D", PL, "Filtr HEPA do Dreame D10 Plus 4 szt. zamiennik", 39.99, "PLN", RE, 4),
    ("DR-HEPA-D", DE, "HEPA Filter 6 Stück für Dreame D10 Plus", 12.49, "EUR", RE, 6),
    ("DR-MAIN-LX", PL, "Szczotka główna do Dreame L20 Ultra L10s Ultra X40 Ultra zamiennik", 89.99, "PLN", RE, 1),
    ("DR-MAIN-LX", "official_dreame", "Szczotka główna Dreame L20 Ultra DuoBrush oryginał", 169.00, "PLN", OR, 1),
    ("DR-MAIN-LX", DE, "Hauptbürste Dreame L10s Ultra L20 Ultra Ersatz, 2er Pack", 29.99, "EUR", RE, 2),
    ("DR-MAIN-D", PL, "Szczotka główna Dreame D10 Plus 2 szt.", 59.99, "PLN", RE, 2),
    ("DR-MAIN-D", DE, "Dreame Original Hauptbürste D10 Plus", 15.99, "EUR", OR, 1),
    ("DR-SIDE-ALL", PL, "6 szt. Szczotka boczna do Dreame L20 L10s X40 D10 Plus", 34.99, "PLN", RE, 6),
    ("DR-SIDE-ALL", DE, "Dreame Original Seitenbürste, 2er Pack", 9.99, "EUR", OR, 2),
    ("DR-SIDE-ALL", AL, "Szczotka boczna Dreame 4 sztuki L10s Ultra L20 Ultra", 29.90, "PLN", RE, 4),
    ("DR-BAG-L", PL, "Dreame oryginalne worki na kurz L10s Ultra / L20 Ultra, 3 szt.", 79.99, "PLN", OR, 3),
    ("DR-BAG-L", PL, "6 szt. Worki na kurz do Dreame L20 Ultra L10s Ultra", 54.99, "PLN", RE, 6),
    ("DR-BAG-L", DE, "8er Pack Staubbeutel für Dreame L10s Ultra L20 Ultra", 17.99, "EUR", RE, 8),
    ("DR-BAG-L", AL, "Worki do stacji Dreame L10s Ultra L20 Ultra 12x", 84.90, "PLN", RE, 12),
    ("DR-BAG-L", "official_dreame", "Worki Dreame L20 Ultra 3 szt. (oryginał)", 85.00, "PLN", OR, 3),
    ("DR-BAG-X", PL, "Zestaw 6 worków Dreame X40 Ultra", 59.99, "PLN", RE, 6),
    ("DR-BAG-X", DE, "Dreame Original Staubbeutel X40 Ultra, 3er Pack", 21.99, "EUR", OR, 3),
    ("DR-BAG-D", PL, "Worki na kurz do Dreame D10 Plus 6 szt.", 44.99, "PLN", RE, 6),
    ("DR-BAG-D", AL, "Dreame D10 Plus worki 10 szt.", 49.90, "PLN", RE, 10),
    ("DR-MOP-L", PL, "Zestaw 4 mopów do Dreame L20 Ultra L10s Ultra zamiennik", 49.99, "PLN", RE, 4),
    ("DR-MOP-L", DE, "6er Pack Wischmopp für Dreame L10s Ultra L20 Ultra", 18.99, "EUR", RE, 6),
    ("DR-MOP-L", "official_dreame", "Mopy Dreame L20 Ultra oryginał 2 szt.", 99.00, "PLN", OR, 2),
    ("DR-MOP-X", PL, "Nakładki mopujące Dreame X40 Ultra 4 szt.", 59.99, "PLN", RE, 4),
    ("DR-MOP-X", DE, "Dreame Original Wischmopp X40 Ultra Doppelpack", 24.99, "EUR", OR, 2),
    ("DR-MOP-D", AL, "Mopy do Dreame D10 Plus 6 szt.", 34.99, "PLN", RE, 6),
    ("DR-MOP-D", DE, "Wischmopp 4er Pack für Dreame D10 Plus", 12.99, "EUR", RE, 4),

    # ------------------------------- Xiaomi -------------------------------
    ("XI-HEPA-X", PL, "Zestaw 4x Filtr HEPA Xiaomi Robot Vacuum X10+ X20+", 42.99, "PLN", RE, 4),
    ("XI-HEPA-X", DE, "Xiaomi Original HEPA Filter X10+ X20+ 2er Pack", 16.99, "EUR", OR, 2),
    ("XI-HEPA-X", "official_xiaomi", "Filtr HEPA Xiaomi Robot Vacuum X10+ – oryginał, 2 szt.", 69.00, "PLN", OR, 2),
    ("XI-HEPA-X", AL, "Filtr HEPA Xiaomi X10+ X20+ 6 pack", 37.90, "PLN", RE, 6),
    ("XI-HEPA-S", PL, "Filtr HEPA do Xiaomi S10+ 4 szt.", 36.99, "PLN", RE, 4),
    ("XI-HEPA-S", AL, "Xiaomi Robot Vacuum S10+ filtr oryginalny, zestaw 2", 59.00, "PLN", OR, 2),
    ("XI-MAIN-X", PL, "Szczotka główna Xiaomi X10+ X20+ zamiennik", 64.99, "PLN", RE, 1),
    ("XI-MAIN-X", DE, "Xiaomi Original Hauptbürste X10+ X20+", 22.99, "EUR", OR, 1),
    ("XI-MAIN-S", PL, "Szczotka główna Xiaomi S10+ 2 sztuki", 59.99, "PLN", RE, 2),
    ("XI-MAIN-S", AL, "Szczotka główna S10+ Xiaomi", 39.99, "PLN", RE, 1),
    ("XI-SIDE-ALL", PL, "6 szt. Szczotka boczna do Xiaomi X10+ S10+ X20+", 32.99, "PLN", RE, 6),
    ("XI-SIDE-ALL", DE, "4er Pack Seitenbürste für Xiaomi X10+ S10+", 8.99, "EUR", RE, 4),
    ("XI-SIDE-ALL", "official_xiaomi", "Szczotka boczna Xiaomi Robot Vacuum (oryginał) 2 szt.", 45.00, "PLN", OR, 2),
    ("XI-BAG-ALL", PL, "Zestaw 6x Worki na kurz Xiaomi Robot Vacuum X10+ S10+ X20+", 49.99, "PLN", RE, 6),
    ("XI-BAG-ALL", DE, "10er Pack Staubbeutel Xiaomi X10+ S10+ X20+", 18.99, "EUR", RE, 10),
    ("XI-BAG-ALL", AL, "Xiaomi oryginalne worki do stacji 3 szt.", 69.00, "PLN", OR, 3),
    ("XI-BAG-ALL", CE, "Worki Xiaomi X10+ S10+ 8 szt. zamiennik", 52.90, "PLN", RE, 8),
    ("XI-MOP-X", PL, "Mop mikrofibra Xiaomi X10+ X20+ 4 szt.", 38.99, "PLN", RE, 4),
    ("XI-MOP-X", DE, "6er Pack Mopptücher Xiaomi X10+ X20+", 15.99, "EUR", RE, 6),
    ("XI-MOP-S", AL, "Nakładki mop Xiaomi S10+ 6 szt.", 36.99, "PLN", RE, 6),
    ("XI-MOP-S", PL, "Xiaomi S10+ mop zamienny 2 szt.", 29.99, "PLN", RE, 2),

    # ------------------------------- iRobot -------------------------------
    ("IR-HEPA-J", PL, "iRobot Roomba j7+ Combo j9+ oryginalny filtr 2 szt.", 79.99, "PLN", OR, 2),
    ("IR-HEPA-J", PL, "6 szt. Filtr do iRobot Roomba j7+ Combo j9+ zamiennik", 44.99, "PLN", RE, 6),
    ("IR-HEPA-J", DE, "6er Pack Filter für iRobot Roomba j7 j7+ Combo j9+", 12.99, "EUR", RE, 6),
    ("IR-HEPA-J", "official_irobot", "Filtr iRobot Roomba j7+ oryginał zestaw 2", 89.00, "PLN", OR, 2),
    ("IR-HEPA-I", PL, "Zestaw 6 filtrów do iRobot Roomba i7+", 39.99, "PLN", RE, 6),
    ("IR-HEPA-I", DE, "iRobot Original Filter i7+ 3er Pack", 25.99, "EUR", OR, 3),
    ("IR-HEPA-I", AL, "Filtr iRobot Roomba i7+ 8 sztuk", 59.90, "PLN", RE, 8),
    ("IR-MAIN-J", "official_irobot", "Szczotki główne iRobot Roomba j7+ Combo j9+ (zestaw 2) oryginał", 159.00, "PLN", OR, 2),
    ("IR-MAIN-J", PL, "Zestaw szczotek głównych do iRobot Roomba j7+ Combo j9+ zamiennik 2 szt.", 99.99, "PLN", RE, 2),
    ("IR-MAIN-J", DE, "Hauptbürsten Set für Roomba j7+ Combo j9+ 2er Pack", 24.99, "EUR", RE, 2),
    ("IR-MAIN-I", PL, "Szczotki główne iRobot Roomba i7+ 2 szt. zamiennik", 79.99, "PLN", RE, 2),
    ("IR-MAIN-I", AL, "iRobot Roomba i7+ oryginalne szczotki główne zestaw 2", 149.00, "PLN", OR, 2),
    ("IR-SIDE-ALL", PL, "iRobot oryginalna szczotka boczna Roomba j7+ i7+ Combo j9+, 3 szt.", 69.99, "PLN", OR, 3),
    ("IR-SIDE-ALL", PL, "10 szt. Szczotki boczne do iRobot Roomba j7+ i7+", 49.99, "PLN", RE, 10),
    ("IR-SIDE-ALL", DE, "6er Pack Seitenbürsten iRobot Roomba i7+ j7+ Combo j9+", 11.99, "EUR", RE, 6),
    ("IR-SIDE-ALL", AL, "Szczotka boczna Roomba 6x j7+ i7+", 29.90, "PLN", RE, 6),
    ("IR-BAG-ALL", PL, "iRobot Clean Base oryginalne worki na kurz 3 szt. j7+ i7+ Combo j9+", 99.99, "PLN", OR, 3),
    ("IR-BAG-ALL", PL, "9 szt. Worki do stacji iRobot Roomba Clean Base j7+ i7+", 69.99, "PLN", RE, 9),
    ("IR-BAG-ALL", DE, "9er Pack Staubbeutel für iRobot Clean Base j7+ i7+", 19.99, "EUR", RE, 9),
    ("IR-BAG-ALL", DE, "iRobot Original Clean Base Beutel, 3er Pack", 24.99, "EUR", OR, 3),
    ("IR-BAG-ALL", AL, "Worki Roomba Clean Base zestaw 12 j7+ i7+ Combo j9+", 74.90, "PLN", RE, 12),
    ("IR-BAG-ALL", "official_irobot", "Worki na kurz Clean Base (3 szt.)", 109.00, "PLN", OR, 3),

    # ------------- tilbud for S7 / Q5 Pro / E10 -------------
    ("RR-HEPA-S", AL, "Filtr HEPA do Roborock S7 6 szt. zamiennik", 39.90, "PLN", RE, 6),
    ("RR-HEPA-Q", DE, "Ersatz HEPA Filter Roborock Q5 Pro Q7 Max 4er Pack", 11.99, "EUR", RE, 4),
    ("RR-MAIN-S", PL, "Szczotka główna Roborock S7 zamiennik 2 szt.", 84.99, "PLN", RE, 2),
    ("RR-MAIN-Q", PL, "Szczotka główna Roborock Q5 Pro zestaw 2 szt.", 79.99, "PLN", RE, 2),
    ("RR-SIDE-ALL", PL, "Zestaw 6 szczotek bocznych Roborock S7 Q5 Pro", 36.99, "PLN", RE, 6),
    ("RR-MOP-Q", DE, "4er Pack Mopptücher Roborock Q5 Pro Q7 Max", 12.99, "EUR", RE, 4),
    ("XI-HEPA-S", DE, "HEPA Filter Xiaomi E10 S10+ 4er Pack", 11.49, "EUR", RE, 4),
    ("XI-MAIN-S", DE, "Hauptbürste Xiaomi E10 S10+ 2er Pack", 19.99, "EUR", RE, 2),
    ("XI-SIDE-ALL", AL, "Szczotka boczna Xiaomi E10 S10+ X10+ 4 szt.", 24.90, "PLN", RE, 4),
    ("XI-MOP-S", DE, "6er Pack Mopptücher Xiaomi E10 S10+", 13.99, "EUR", RE, 6),
]


# --------------------------------------------------------------------------
def _summary(brand: str, name: str, year: int, dock: int) -> tuple[str, str]:
    dock_pl = "ze stacją opróżniającą (worki)" if dock else "bez stacji opróżniającej (pojemnik na kurz)"
    dock_en = "with an auto-empty dock (dust bags)" if dock else "without an auto-empty dock (onboard bin)"
    return (
        f"Robot sprzątający {brand} {name} ({year}), {dock_pl}. "
        f"Sprawdź, które filtry, szczotki, worki i mopy pasują – i ile naprawdę kosztuje jedna sztuka.",
        f"{brand} {name} ({year}) robot vacuum, {dock_en}. "
        f"See which filters, brushes, bags and mop pads fit – and what one piece really costs.",
    )


PLACEHOLDER_TAGS = {"amazon_pl": "czesciradar-21", "amazon_de": "czesciradar0b-21"}  # byttes mot AMAZON_*_TAG ved bygging


def seed_url(store: tuple, title: str) -> str:
    """Realistisk testlenke (søkeside, ikke oppdiktet produkt-ID) med placeholder-tag for Amazon."""
    key, tpl = store[0], store[6]
    url = tpl.replace("{q}", quote_plus(title))
    if key in PLACEHOLDER_TAGS:
        url += "&tag=" + PLACEHOLDER_TAGS[key]
    return url


def build(db_path: Path = DB_PATH, updated: str | None = None) -> Path:
    updated = updated or date.today().isoformat()
    conv = CurrencyConverter.from_env()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    brand_id = {}
    for slug, name, accent, soft, tpl, ten in BRANDS:
        cur = con.execute(
            "INSERT INTO brands(slug,name,accent,accent_soft,tagline_pl,tagline_en) VALUES(?,?,?,?,?,?)",
            (slug, name, accent, soft, tpl, ten),
        )
        brand_id[slug] = cur.lastrowid
    brand_name = {b[0]: b[1] for b in BRANDS}

    part_id = {}
    part_name = {}
    for key, fg, npl, nen, ppl, pen, desc, order in PART_TYPES:
        cur = con.execute(
            "INSERT INTO part_types(slug,filter_group,name_pl,name_en,plural_pl,plural_en,description_pl,sort_order) VALUES(?,?,?,?,?,?,?,?)",
            (key, fg, npl, nen, ppl, pen, desc, order),
        )
        part_id[key], part_name[key] = cur.lastrowid, npl

    model_id = {}
    for slug, brand, name, series, year, dock, pop in MODELS:
        spl, sen = _summary(brand_name[brand], name, year, dock)
        cur = con.execute(
            "INSERT INTO models(brand_id,brand,model_name,slug,series,release_year,has_dock,popularity,summary_pl,summary_en) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (brand_id[brand], brand_name[brand], name, slug, series, year, dock, pop, spl, sen),
        )
        model_id[slug] = cur.lastrowid

    group_id, group_part = {}, {}
    for code, part, brand, series, models, npl, nen in GROUPS:
        cur = con.execute(
            "INSERT INTO compatible_groups(code,group_name,part_type_id,brand_id,series_label,note_pl,note_en) VALUES(?,?,?,?,?,?,?)",
            (code, f"{part_name[part]} – {brand_name[brand]} {series}", part_id[part], brand_id[brand], series, npl, nen),
        )
        group_id[code], group_part[code] = cur.lastrowid, part_id[part]
        for m in models:
            con.execute("INSERT INTO model_compatibility(model_id,compatible_group_id) VALUES(?,?)", (model_id[m], cur.lastrowid))

    store_row, store_id = {}, {}
    for st in STORES:
        key, name, kind, country, currency, color, tpl = st
        cur = con.execute(
            "INSERT INTO stores(key,name,kind,country,currency,color,url_template) VALUES(?,?,?,?,?,?,?)",
            (key, name, kind, country, currency, color, tpl),
        )
        store_id[key], store_row[key] = cur.lastrowid, st

    for code, store, title, price, currency, original, qty in OFFERS:
        info = parse_pack(title)
        if info.qty != qty:
            raise SystemExit(f"seed: parser ga {info.qty}, forventet {qty}: {title!r}")
        st = store_row[store]
        con.execute(
            "INSERT INTO offers(compatible_group_id,part_type_id,store_id,store_name,country,title,total_price,currency,"
            "pack_quantity,unit_price,unit_price_pln,is_original,affiliate_url,source,last_updated) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (group_id[code], group_part[code], store_id[store], st[1], st[3], title, price, currency, info.qty,
             float(unit_price(price, info.qty)), float(conv.unit_price_pln(price, currency, info.qty)),
             original, seed_url(st, title), "seed", updated),
        )

    # modeller godkjent via process_suggestions.py overlever en ny seed
    from process_suggestions import apply_accepted
    apply_accepted(con)

    con.commit()
    con.close()
    return db_path


if __name__ == "__main__":
    path = build()
    con = sqlite3.connect(path)
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("brands", "models", "part_types", "compatible_groups", "model_compatibility", "stores", "offers")}
    con.close()
    print(f"Wrote {path.relative_to(ROOT)}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
