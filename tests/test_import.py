import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import import_offers  # noqa: E402
import seed  # noqa: E402


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "parts.db"
        seed.build(self.db)
        import_offers.DB = self.db

    def tearDown(self):
        self.tmp.cleanup()

    def run_csv(self, text, *args):
        p = Path(self.tmp.name) / "o.csv"
        p.write_text(text, encoding="utf-8")
        return import_offers.main([str(p), *args])

    def count(self):
        return sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM offers").fetchone()[0]

    def test_example_validates(self):
        self.assertEqual(import_offers.main([str(ROOT / "data" / "offers.example.csv"), "--dry-run"]), 0)

    def test_replace(self):
        rc = self.run_csv('group_code,store_key,title,price,currency,is_original,url\nRR-HEPA-S,amazon_pl,"Zestaw 4x Filtr HEPA test",49.99,PLN,0,\n', "--replace")
        self.assertEqual((rc, self.count()), (0, 1))

    def test_bad_rows_abort_everything(self):
        before = self.count()
        rc = self.run_csv('group_code,store_key,title,price,currency,is_original,url\nNOPE,amazon_pl,"Zestaw 4x Filtr HEPA test",49.99,PLN,0,\n', "--replace")
        self.assertEqual((rc, self.count()), (1, before))


if __name__ == "__main__":
    unittest.main()


class BuildAfterImportTests(unittest.TestCase):
    def test_build_survives_sparse_feed(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "s"
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", "private", ".env"))
            (work / "o.csv").write_text(
                'group_code,store_key,title,price,currency,is_original,url\n'
                'RR-HEPA-S,amazon_pl,"Zestaw 4x Filtr HEPA test",49.99,PLN,0,\n'
                'RR-HEPA-S,amazon_de,"6er Pack HEPA Filter test",12.99,EUR,0,\n', encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("OWNER_", "DEMO_"))}
            for cmd in (["import_offers.py", "o.csv", "--replace"], ["build.py"]):
                r = subprocess.run([sys.executable, *cmd], cwd=work, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertTrue((work / "dist" / "model" / "roborock-s8" / "index.html").exists())
