"""Sanity checks on the seed data (titles must parse to the declared quantity)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import seed  # noqa: E402
from parser import parse_pack_quantity  # noqa: E402


class SeedTests(unittest.TestCase):
    def test_every_title_parses_to_declared_qty(self):
        for code, store, title, price, cur, orig, qty in seed.OFFERS:
            with self.subTest(title=title):
                self.assertEqual(parse_pack_quantity(title), qty)

    def test_volume(self):
        self.assertEqual(len(seed.MODELS), 18)
        self.assertGreaterEqual(len(seed.OFFERS), 60)

    def test_every_group_has_two_offers_and_valid_refs(self):
        groups = {g[0] for g in seed.GROUPS}
        stores = {s[0] for s in seed.STORES}
        models = {m[0] for m in seed.MODELS}
        counts = {g: 0 for g in groups}
        for code, store, *_ in seed.OFFERS:
            self.assertIn(code, groups)
            self.assertIn(store, stores)
            counts[code] += 1
        for g in seed.GROUPS:
            self.assertTrue(set(g[4]) <= models, g[0])
        self.assertTrue(all(n >= 2 for n in counts.values()), counts)

    def test_requested_sharing(self):
        by_code = {g[0]: set(g[4]) for g in seed.GROUPS}
        self.assertTrue({"roborock-s7-maxv-ultra", "roborock-s8"} <= by_code["RR-SIDE-ALL"])
        self.assertTrue({"roborock-s7-maxv-ultra", "roborock-s8"} <= by_code["RR-HEPA-S"])
        self.assertTrue({"dreame-l10s-ultra", "dreame-l20-ultra"} <= by_code["DR-BAG-L"])


if __name__ == "__main__":
    unittest.main()
