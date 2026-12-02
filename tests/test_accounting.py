import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import accounting_log as acc  # noqa: E402
from envfile import parse_env  # noqa: E402

VALID = "44051401359"  # offisielt eksempel-PESEL (fiktiv)


class PeselTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertTrue(acc.pesel_is_valid(VALID))
        self.assertFalse(acc.pesel_is_valid("44051401358"))
        self.assertFalse(acc.pesel_is_valid("123"))
        self.assertFalse(acc.pesel_is_valid(""))

    def test_mask(self):
        self.assertEqual(acc.mask_pesel(VALID), "*******1359")
        self.assertNotIn(VALID[:7], acc.mask_pesel(VALID))


class LogicTests(unittest.TestCase):
    def E(self, d, pln):
        return acc.Entry(date.fromisoformat(d), "Amazon Associates", "", D(pln), "PLN", D(1), D(pln))

    def test_quarters(self):
        t = acc.quarter_totals([self.E("2026-03-31", "100"), self.E("2026-04-01", "50"), self.E("2026-06-30", "25.50")])
        self.assertEqual(t[(2026, 1)], D("100"))
        self.assertEqual(t[(2026, 2)], D("75.50"))

    def test_thresholds(self):
        lim = acc.DEFAULT_LIMIT
        self.assertEqual(acc.assess(D("100"), lim)[0], "ok")
        self.assertEqual(acc.assess(D("8200"), lim)[0], "warn")
        self.assertEqual(acc.assess(D("9800"), lim)[0], "alarm")
        self.assertEqual(acc.assess(D("10813.51"), lim)[0], "over")
        self.assertEqual(acc.assess(lim, lim)[0], "alarm")

    def test_roundtrip_and_eur(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "private" / "e.csv"
            e = [acc.Entry(date(2026, 2, 3), "Amazon Associates", "n", D("12.40"), "EUR", D("4.2815"), acc.money(D("12.40") * D("4.2815")))]
            acc.write_entries(p, e, "Jan Test", VALID)
            back = acc.read_entries(p)
            self.assertEqual(back[0].pln, D("53.09"))
            self.assertIn("PESEL", p.read_text(encoding="utf-8"))
            self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")


class EnvTests(unittest.TestCase):
    def test_parse(self):
        env = parse_env('# c\nA="x y"\nB=1 # kommentar\nC=\n')
        self.assertEqual(env, {"A": "x y", "B": "1", "C": ""})


if __name__ == "__main__":
    unittest.main()
