"""PESEL/navn skal aldri kunne havne i det offentlige."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAKE_PESEL = "44051401359"
FAKE_NAME = "Zyx Qwerty Testowy"


class PrivacyTests(unittest.TestCase):
    def test_gitignore_has_secrets(self):
        lines = (ROOT / ".gitignore").read_text().splitlines()
        for needed in (".env", "private/"):
            self.assertIn(needed, lines)
        self.assertTrue((ROOT / ".env.example").is_file())

    def test_env_example_has_no_values(self):
        txt = (ROOT / ".env.example").read_text()
        for key in ("OWNER_PESEL", "OWNER_FULL_NAME", "AMAZON_PL_TAG", "AMAZON_DE_TAG", "AWIN_PUBLISHER_ID", "ADSENSE_CLIENT_ID"):
            self.assertRegex(txt, rf'(?m)^{key}=""$')

    def test_git_ignores_env_and_private(self):
        if not shutil.which("git") or not (ROOT / ".git").exists():
            self.skipTest("ingen git-repo")
        for f in (".env", "private/ewidencja_sprzedazy_2026.csv"):
            r = subprocess.run(["git", "check-ignore", "-q", f], cwd=ROOT)
            self.assertEqual(r.returncode, 0, f"{f} er ikke ignorert")

    def test_templates_and_dist_have_no_pesel_like_numbers(self):
        rx = re.compile(r"(?<!\d)\d{11}(?!\d)")
        for folder in ("templates", "assets", "dist"):
            for p in (ROOT / folder).rglob("*"):
                if p.is_file() and p.suffix in {".html", ".css", ".js", ".xml", ".txt", ".svg"}:
                    self.assertIsNone(rx.search(p.read_text(encoding="utf-8")), f"11-sifret tall i {p}")

    def test_build_ignores_owner_variables(self):
        """Bygger i en kopi med fake OWNER_* i .env og sjekker at ingenting lekker."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "site"
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", "private"))
            (work / ".env").write_text(
                f'OWNER_PESEL="{FAKE_PESEL}"\nOWNER_FULL_NAME="{FAKE_NAME}"\nAMAZON_PL_TAG="mintag-21"\n', encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("OWNER_", "AMAZON_"))}
            r = subprocess.run([sys.executable, "build.py"], cwd=work, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            blob = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (work / "dist").rglob("*") if p.is_file())
            self.assertNotIn(FAKE_PESEL, blob)
            self.assertNotIn(FAKE_NAME, blob)
            self.assertIn("tag=mintag-21", blob)  # offentlig partner-ID skal derimot brukes
            self.assertIn("Jako Partner Amazon zarabiam na kwalifikujących się zakupach", blob)
            self.assertIn("As an Amazon Associate I earn from qualifying purchases", blob)


if __name__ == "__main__":
    unittest.main()
