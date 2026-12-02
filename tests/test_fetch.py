import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fetch_prices as fp  # noqa: E402
import seed  # noqa: E402
from parser import CurrencyConverter  # noqa: E402


class FetchTests(unittest.TestCase):
    def setUp(self):
        self._seed_file()
        self.conv = CurrencyConverter()

    def _seed_file(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp()) / "t.db"
        seed.build(tmp)
        self.con = sqlite3.connect(tmp)

    def rows(self):
        return fp.read_feed((ROOT / "data" / "sample_feed.csv").read_bytes())

    def test_sample_feed_saves_matching_rows_only(self):
        st = fp.run(self.rows(), self.con, self.conv)
        self.assertEqual((st["saved"], st["skipped"]), (5, 2))
        n = self.con.execute("SELECT COUNT(*) FROM offers WHERE source='awin'").fetchone()[0]
        self.assertEqual(n, 5)

    def test_unit_price_and_original_flag(self):
        fp.run(self.rows(), self.con, self.conv)
        r = self.con.execute("SELECT pack_quantity, unit_price_pln, is_original FROM offers WHERE source='awin' AND title LIKE 'Oryginalny filtr%'").fetchone()
        self.assertEqual((r[0], r[1], r[2]), (2, 19.95, 1))
        eur = self.con.execute("SELECT unit_price_pln FROM offers WHERE source='awin' AND title LIKE 'Szczotka boczna Dreame%'").fetchone()[0]
        self.assertAlmostEqual(eur, 20.32, places=2)

    def test_rerun_is_idempotent(self):
        fp.run(self.rows(), self.con, self.conv)
        fp.run(self.rows(), self.con, self.conv)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM offers WHERE source='awin'").fetchone()[0], 5)

    def test_stale_awin_offers_pruned(self):
        fp.run(self.rows(), self.con, self.conv)
        self.con.execute("UPDATE offers SET last_updated='2000-01-01' WHERE source='awin' AND title LIKE 'Nakładki%'")
        fp.run(self.rows()[:1], self.con, self.conv)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM offers WHERE source='awin' AND title LIKE 'Nakładki%'").fetchone()[0], 0)

    def test_rejects_non_https_and_bad_price(self):
        bad = [{"product_name": "Filtr HEPA Roborock S7 zestaw 2", "search_price": "10", "currency": "PLN", "aw_deep_link": "http://x.pl"},
               {"product_name": "Filtr HEPA Roborock S7 zestaw 2", "search_price": "abc", "currency": "PLN", "aw_deep_link": "https://x.pl"}]
        self.assertEqual(fp.run(bad, self.con, self.conv)["saved"], 0)

    def test_download_requires_https(self):
        with self.assertRaises(ValueError):
            fp.download("http://example.com/feed.csv")

    def test_xml_feed(self):
        xml = b"<feed><product><product_name>Filtr HEPA Roborock S7 2 szt.</product_name><search_price>20</search_price></product></feed>"
        self.assertEqual(fp.read_feed(xml)[0]["search_price"], "20")


if __name__ == "__main__":
    unittest.main()
