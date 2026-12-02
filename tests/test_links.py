import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

ALLEGRO = {"key": "allegro", "url_template": "https://allegro.pl/listing?string={q}"}
AMZ = {"key": "amazon_pl", "url_template": "https://www.amazon.pl/s?k={q}"}


class LinkTests(unittest.TestCase):
    def setUp(self):
        self._old = dict(os.environ)
        for k in ("ALLEGRO_LINK_TEMPLATE", "AMAZON_PL_TAG", "AMAZON_DE_TAG"):
            os.environ.pop(k, None)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self._old)

    def test_plain_without_config(self):
        self.assertEqual(build.offer_link(ALLEGRO, "filtr hepa"), "https://allegro.pl/listing?string=filtr+hepa")

    def test_allegro_template(self):
        os.environ["ALLEGRO_LINK_TEMPLATE"] = "https://partner.example/c?id=42&to={url_enc}"
        link = build.offer_link(ALLEGRO, "filtr hepa")
        self.assertTrue(link.startswith("https://partner.example/c?id=42&to=https%3A%2F%2Fallegro.pl%2Flisting"))

    def test_invalid_templates_ignored(self):
        for bad in ("http://insecure.example/{url_enc}", "javascript:alert({url})", "https://no-placeholder.example/"):
            os.environ["ALLEGRO_LINK_TEMPLATE"] = bad
            self.assertEqual(build.offer_link(ALLEGRO, "x"), "https://allegro.pl/listing?string=x")

    def test_amazon_tag(self):
        os.environ["AMAZON_PL_TAG"] = "abc-21"
        self.assertTrue(build.offer_link(AMZ, "x").endswith("&tag=abc-21") or "?k=x&tag=abc-21" in build.offer_link(AMZ, "x"))

    def test_amazon_pl_falls_back_to_default_tag(self):
        self.assertIn("tag=czesciradar-21", build.offer_link(AMZ, "x"))

    def test_amazon_de_tag_from_env_and_stored_tag_replaced(self):
        os.environ["AMAZON_DE_TAG"] = "de-tag-21"
        de = {"key": "amazon_de", "url_template": "https://www.amazon.de/s?k={q}"}
        link = build.offer_link(de, "x", "https://www.amazon.de/s?k=x&tag=old-21")
        self.assertEqual(link, "https://www.amazon.de/s?k=x&tag=de-tag-21")

    def test_tag_added_by_host_even_for_other_store_key(self):
        os.environ["AMAZON_PL_TAG"] = "pl-21"
        other = {"key": "feed_x", "url_template": "https://example.org/?q={q}"}
        self.assertEqual(build.offer_link(other, "x", "https://www.amazon.pl/dp/B000"), "https://www.amazon.pl/dp/B000?tag=pl-21")


if __name__ == "__main__":
    unittest.main()
