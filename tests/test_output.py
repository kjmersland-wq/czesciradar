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

    def test_html_is_single_language(self):
        for page in self.pages():
            html = page.read_text(encoding="utf-8")
            self.assertNotIn('class="i-en"', html, page)
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertIn(">modeli<", index)
        self.assertNotIn(">models<", index)
        self.assertIn('data-t-en="models"', index)

    def test_single_suggest_form_with_hidden_honeypot(self):
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertEqual(index.count('<form class="suggest-form"'), 1)
        self.assertIn('class="hidden" style="display:none" aria-hidden="true"', index)
        self.assertIn('name="website" tabindex="-1"', index)

    def test_model_cards_label_part_prices(self):
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertRegex(index, r"Filtr:</span>")
        self.assertRegex(index, r"Od \d+,\d\d&nbsp;zł za sztukę")
        self.assertNotIn("Od …", index)

    def test_deal_cards_have_sponsored_cta(self):
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        ctas = re.findall(r'<a class="dc-cta"[^>]*>', index)
        self.assertEqual(len(ctas), 6)
        for a in ctas:
            self.assertIn('rel="nofollow sponsored noopener noreferrer"', a)

    def test_footer_legal_pages_exist(self):
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        for slug in ("polityka-prywatnosci", "linki-partnerskie", "kontakt"):
            self.assertIn(f'href="/{slug}/"', index)
            page = (self.dist / slug / "index.html").read_text(encoding="utf-8")
            self.assertGreater(len(page), 3000)
            self.assertIn("Amazon", page)

    def test_no_placeholder_or_dead_outbound_links(self):
        bad = re.compile(r'href="(?:#"|https?://(?:[\w.-]*\.)?example\.(?:com|org)|http://)')
        for page in self.pages():
            self.assertIsNone(bad.search(page.read_text(encoding="utf-8")), page)
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertRegex(index, r'href="https://www\.amazon\.(pl|de)/s\?k=')
        self.assertIn("tag=czesciradar-21", index)  # PL-fallback når AMAZON_PL_TAG ikke er satt
        self.assertNotIn("tag=czesciradar0b", index)  # gammel DE-placeholder skal ikke lenger brukes

    def test_google_verification_file_in_dist_root(self):
        f = self.dist / "googleb69a69238e62ab6c.html"
        self.assertEqual(f.read_text(encoding="utf-8"), "google-site-verification: googleb69a69238e62ab6c.html")

    def test_all_offer_links_are_tagged_amazon_search_links(self):
        index_and_models = list(self.dist.glob("model/*/index.html"))
        self.assertTrue(index_and_models)
        for page in index_and_models:
            html = page.read_text(encoding="utf-8")
            hrefs = re.findall(r'href="(https://[^"]*(?:amazon|allegro|ceneo)[^"]*)"', html)
            for h in hrefs:
                self.assertRegex(h, r"^https://www\.amazon\.(pl|de)/s\?k=", page)
            for h in (x for x in hrefs if "amazon.pl" in x):
                self.assertIn("tag=czesciradar-21", h)

    def test_info_bar_replaces_demo_banner(self):
        index = (self.dist / "index.html").read_text(encoding="utf-8")
        self.assertIn("Porównujemy ceny za sztukę w sklepach w Polsce i Niemczech (Amazon.pl, Amazon.de).", index)
        self.assertNotIn("Wersja demonstracyjna", index)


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
