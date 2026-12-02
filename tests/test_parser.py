"""Run with:  python -m unittest discover -s tests -v"""
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from parser import (  # noqa: E402
    CurrencyConverter,
    parse_pack,
    parse_pack_quantity,
    round_money,
    unit_price,
    unit_price_from_title,
)

D = Decimal


class PackQuantityTests(unittest.TestCase):
    CASES = [
        # --- Polish ---
        ("Zestaw 4x Filtr HEPA do Roborock S8", 4),
        ("Filtr HEPA 4 szt. do Roborock", 4),
        ("Filtr HEPA 4 sztuki zamiennik", 4),
        ("Worki na kurz 6 sztuk Dreame", 6),
        ("6 szt. Worki na kurz do Dreame L20 Ultra", 6),
        ("6szt Worki na kurz", 6),
        ("Zestaw 2 szczotki boczne", 2),
        ("zestaw 2", 2),
        ("Komplet 3 filtrów Xiaomi", 3),
        ("Szczotka boczna Roomba 6x j7+ i7+ i5+", 6),
        ("Worki do stacji Dreame 12x", 12),
        ("Zestaw szczotek głównych do Roomba j7+ zamiennik 2 szt.", 2),
        ("Dwupak filtrów HEPA", 2),
        # --- German ---
        ("4er Pack Seitenbürsten für Roborock", 4),
        ("4er-Pack Seitenbürsten", 4),
        ("10er Pack Staubbeutel", 10),
        ("6er Set Mopptücher", 6),
        ("HEPA Filter 6 Stück für Dreame D10 Plus", 6),
        ("Staubbeutel Roborock Q Revo 8 Stück", 8),
        ("Seitenbürste 4 Stk.", 4),
        ("Dreame Original Wischmopp X40 Ultra Doppelpack", 2),
        ("Set von 3 Filtern", 3),
        # --- English ---
        ("6 pack HEPA filters for Roborock", 6),
        ("6-pack HEPA filters", 6),
        ("Pack of 8 dust bags", 8),
        ("2 pcs side brush", 2),
        ("10 pieces mop pads", 10),
        ("12 PCS Dust Bags", 12),
        ("3-pak filtrów", 3),
        # --- defaults / no pack info ---
        ("Szczotka główna Roborock S7 MaxV Ultra", 1),
        ("Oryginalny filtr HEPA Dreame L20 Ultra", 1),
        ("Filtr HEPA Roborock S8 Pro Ultra (1 szt.) – oryginał", 1),
        ("", 1),
    ]

    def test_cases(self):
        for title, expected in self.CASES:
            with self.subTest(title=title):
                self.assertEqual(parse_pack_quantity(title), expected)

    def test_model_names_are_not_quantities(self):
        # "X10+" / "S8" / "L10s" / "Q7 Max" / "j7+" must never be read as counts.
        for title in [
            "Filtr Xiaomi Robot Vacuum X10+ X20+",
            "Szczotka Roborock S8 Pro Ultra",
            "Dreame L10s Ultra L20 Ultra X40",
            "iRobot Roomba j7+ j9+ i7+",
            "Roborock Q7 Max",
        ]:
            with self.subTest(title=title):
                self.assertEqual(parse_pack_quantity(title), 1)

    def test_dimensions_are_ignored(self):
        self.assertEqual(parse_pack_quantity("Mop 10x10 cm zamiennik"), 1)

    def test_mixed_bundle_is_summed(self):
        self.assertEqual(parse_pack_quantity("2x Filtr HEPA + 2x Szczotka boczna"), 4)
        self.assertEqual(parse_pack_quantity("2 szt. filtr und 3 szt. Bürste"), 5)

    def test_repeated_count_is_not_double_counted(self):
        self.assertEqual(parse_pack_quantity("Filtr HEPA 4 szt. (4 pcs)"), 4)

    def test_priority_explicit_beats_set_word(self):
        info = parse_pack("Zestaw 2 filtry HEPA, razem 6 szt.")
        self.assertEqual(info.qty, 6)
        self.assertEqual(info.rule, "unit_word")

    def test_pack_info_fields(self):
        info = parse_pack("4er Pack Seitenbürsten")
        self.assertEqual((info.qty, info.rule, info.explicit), (4, "er_pack", True))
        none = parse_pack("Szczotka")
        self.assertEqual((none.qty, none.rule, none.explicit), (1, "default", False))

    def test_out_of_range_ignored(self):
        self.assertEqual(parse_pack_quantity("0 szt. filtr"), 1)
        self.assertEqual(parse_pack_quantity("500 szt. filtr"), 1)  # 3 digits max -> 500 > MAX


class UnitPriceTests(unittest.TestCase):
    def test_exact_division(self):
        self.assertEqual(unit_price("54.00", 4), D("13.50"))
        self.assertEqual(unit_price(49.99, 4), D("12.50"))  # 12.4975 -> half-up

    def test_half_up_rounding(self):
        self.assertEqual(round_money("2.675"), D("2.68"))
        self.assertEqual(round_money(D("0.005")), D("0.01"))

    def test_from_title(self):
        self.assertEqual(unit_price_from_title("Zestaw 4x Filtr HEPA", "49.99"), (4, D("12.50")))
        self.assertEqual(unit_price_from_title("Szczotka główna", "69.99"), (1, D("69.99")))

    def test_invalid_qty(self):
        with self.assertRaises(ValueError):
            unit_price(10, 0)


class CurrencyTests(unittest.TestCase):
    def test_default_rate(self):
        c = CurrencyConverter()
        self.assertEqual(c.eur_pln, D("4.30"))
        self.assertEqual(c.convert("9.99", "EUR", "PLN"), D("42.96"))
        self.assertEqual(c.to_pln("10", "PLN"), D("10.00"))

    def test_custom_rate_and_reverse(self):
        c = CurrencyConverter(D("4.50"))
        self.assertEqual(c.convert(10, "EUR", "PLN"), D("45.00"))
        self.assertEqual(c.convert(45, "PLN", "EUR"), D("10.00"))

    def test_unit_price_pln_converts_after_dividing(self):
        c = CurrencyConverter(D("4.30"))
        # 9.99 EUR / 4 = 2.4975 EUR = 10.74 PLN (10.739...)
        self.assertEqual(c.unit_price_pln("9.99", "EUR", 4), D("10.74"))
        self.assertEqual(c.unit_price_pln("49.99", "PLN", 4), D("12.50"))

    def test_side_by_side_de_vs_pl(self):
        c = CurrencyConverter()
        de = c.unit_price_pln("9.99", "EUR", parse_pack_quantity("4er Pack Seitenbürsten"))
        pl = c.unit_price_pln("39.99", "PLN", parse_pack_quantity("6 szt. Szczotka boczna"))
        self.assertLess(pl, de)

    def test_env(self):
        import os

        os.environ["EUR_PLN_RATE"] = "4,25"
        try:
            self.assertEqual(CurrencyConverter.from_env().eur_pln, D("4.25"))
        finally:
            del os.environ["EUR_PLN_RATE"]
        self.assertEqual(CurrencyConverter.from_env().eur_pln, D("4.30"))

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            CurrencyConverter(D("0"))
        with self.assertRaises(ValueError):
            CurrencyConverter().convert(1, "USD", "PLN")


if __name__ == "__main__":
    unittest.main()
