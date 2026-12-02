"""Bygger en kopi (DEMO_DATA=0) og sjekker produksjonskrav: lenker, SEO, headere."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.work = Path(cls.tmp.name) / "site"
        shutil.copytree(ROOT, cls.work, ignore=shutil.ignore_patterns(".git", "dist", "__pycache__", "private", ".env"))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OWNER_", "AMAZON_", "SITE_URL", "DEMO_DATA"))}
        env["DEMO_DATA"] = "0"
        r = subprocess.run([sys.executable, "build.py"], cwd=cls.work, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        cls.dist = cls.work / "dist"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def pages(self):
        return list(self.dist.rglob("*.html"))

    def test_internal_links_and_assets_resolve(self):
        rx = re.compile(r'(?:href|src)="(/[^"#?]*)')
        missing = []
        for page in self.pages():
            for m in rx.finditer(page.read_text(encoding="utf-8")):
                path = m.group(1)
                target = self.dist / path.lstrip("/")
                if path.endswith("/"):
                    target = target / "index.html"
                if not target.is_file():
                    missing.append((page.name, path))
        self.assertEqual(missing, [])

    def test_production_seo(self):
        home = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertIn("index, follow", home)
        self.assertIn('<link rel="canonical" href="https://czesciradar.com/">', home)
        self.assertIn('property="og:image"', home)
        self.assertEqual(home.count("<h1"), 1)
        robots = (self.dist / "robots.txt").read_text()
        self.assertIn("Sitemap: https://czesciradar.com/sitemap.xml", robots)
        self.assertNotIn("Disallow: /\n", robots)

    def test_sponsored_links(self):
        for page in (self.dist / "model").rglob("index.html"):
            html = page.read_text(encoding="utf-8")
            for tag in re.findall(r'<a class="btn-buy"[^>]*>', html):
                self.assertIn("nofollow sponsored", tag)
                self.assertIn('target="_blank"', tag)

    def test_icons_and_headers(self):
        for f in ("favicon.ico", "apple-touch-icon.png", "site.webmanifest", "_headers", "404.html", "sitemap.xml"):
            self.assertTrue((self.dist / f).is_file(), f)
        h = (self.dist / "_headers").read_text()
        self.assertIn("Content-Security-Policy", h)
        self.assertIn("Strict-Transport-Security", h)


class DemoModeTests(unittest.TestCase):
    def test_demo_default_is_noindex(self):
        dist = ROOT / "dist"
        if not (dist / "index.html").exists():
            self.skipTest("dist mangler")
        env_demo = os.environ.get("DEMO_DATA")
        if env_demo and env_demo.lower() in ("0", "false", "no"):
            self.skipTest("bygget med DEMO_DATA=0")
        self.assertIn("noindex", (dist / "index.html").read_text(encoding="utf-8"))
        self.assertIn("Disallow: /", (dist / "robots.txt").read_text())


if __name__ == "__main__":
    unittest.main()
