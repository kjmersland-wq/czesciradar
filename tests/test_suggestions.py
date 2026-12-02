import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import process_suggestions as ps  # noqa: E402
import seed  # noqa: E402


class FakeGH:
    def __init__(self):
        self.log = []

    def comment(self, n, t): self.log.append(("comment", n, t))
    def close(self, n, reason="completed"): self.log.append(("close", n, reason))
    def add_label(self, n, l): self.log.append(("label+", n, l))
    def remove_label(self, n, l): self.log.append(("label-", n, l))


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._acc = ps.ACCEPTED
        ps.ACCEPTED = self.tmp / "accepted.json"
        db = seed.build(self.tmp / "t.db")
        self.con = sqlite3.connect(db)
        self.gh = FakeGH()

    def tearDown(self):
        ps.ACCEPTED = self._acc
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_issue(self, brand, model, forced=False, n=1):
        issue = {"number": n, "title": f"Model suggestion: {brand} {model}", "body": f"brand: {brand}\nmodel: {model}\nnotify: no"}
        return ps.process_issue(self.gh, self.con, issue, "https://x.test", forced)

    def groups_of(self, slug):
        return {r[0] for r in self.con.execute(
            "SELECT g.code FROM model_compatibility mc JOIN models m ON m.id=mc.model_id JOIN compatible_groups g ON g.id=mc.compatible_group_id WHERE m.slug=?", (slug,))}

    def test_parse(self):
        self.assertEqual(ps.parse_issue("x", "brand: Dreame\nmodel:  L40  Ultra \nnotify: yes"), ("Dreame", "L40 Ultra"))
        self.assertEqual(ps.parse_issue("Model suggestion: Roborock Q Revo MaxV", ""), ("Roborock", "Q Revo MaxV"))

    def test_keyword_s8(self):
        self.assertEqual(self.run_issue("Roborock", "S8 MaxV Ultra"), "added")
        g = self.groups_of("roborock-s8-maxv-ultra")
        self.assertIn("RR-HEPA-S", g)
        self.assertNotIn("RR-HEPA-Q", g)

    def test_keyword_q_revo(self):
        self.assertEqual(self.run_issue("Roborock", "Q Revo MaxV"), "added")
        g = self.groups_of("roborock-q-revo-maxv")
        self.assertIn("RR-HEPA-Q", g)
        self.assertIn("RR-BAG-Q", g)

    def test_brand_default(self):
        self.assertEqual(self.run_issue("Dreame", "L40 Ultra"), "added")
        self.assertTrue(self.groups_of("dreame-l40-ultra"))

    def test_added_model_logged_and_closed(self):
        self.run_issue("Roborock", "S8 MaxV Ultra")
        self.assertIn(("close", 1, "completed"), self.gh.log)
        self.assertIn("roborock-s8-maxv-ultra", json.loads(ps.ACCEPTED.read_text()) [0]["slug"])

    def test_existing_model_links_to_page(self):
        self.assertEqual(self.run_issue("Roborock", "s8"), "exists")
        self.assertTrue(any("/model/roborock-s8/" in e[2] for e in self.gh.log if e[0] == "comment"))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM models").fetchone()[0], 18)

    def test_existing_with_roomba_prefix(self):
        self.assertEqual(self.run_issue("iRobot", "j7+"), "exists")

    def test_rejects_spam_links_html_and_unknown_brand(self):
        for brand, model in [("Roborock", "buy at spam.com"), ("Roborock", "<b>x</b>"), ("Dreame", "aaaaaaaaa1"),
                             ("Dreame", "fuck 3000"), ("Foobar", "X1"), ("Dreame", "http://x.y")]:
            self.assertEqual(self.run_issue(brand, model), "rejected", (brand, model))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM models").fetchone()[0], 18)

    def test_brand_without_parts_needs_review(self):
        self.assertEqual(self.run_issue("Ecovacs", "Deebot X2"), "needs-review")
        self.assertIn(("label+", 1, "needs-review"), self.gh.log)
        self.assertNotIn(("close", 1, "completed"), self.gh.log)

    def test_annet_with_brand_in_name(self):
        self.assertEqual(self.run_issue("Annet", "Xiaomi X30+"), "added")

    def test_seed_reapplies_accepted(self):
        self.run_issue("Roborock", "S8 MaxV Ultra")
        db2 = seed.build(self.tmp / "t2.db")
        con = sqlite3.connect(db2)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM models WHERE slug='roborock-s8-maxv-ultra'").fetchone()[0], 1)

    def test_slug_collision(self):
        self.run_issue("Dreame", "L40 Ultra")
        self.run_issue("Dreame", "L40-Ultra", n=2)  # annen skrivemåte, samme slug-base men finnes -> exists eller -2
        slugs = [r[0] for r in self.con.execute("SELECT slug FROM models WHERE slug LIKE 'dreame-l40%'")]
        self.assertEqual(len(slugs), len(set(slugs)))


@unittest.skipUnless(shutil.which("node"), "node ikke installert")
class FunctionTests(unittest.TestCase):
    def js(self, code):
        out = subprocess.run(["node", "--input-type=module", "-e",
                              f"import * as m from '{(ROOT / 'functions/api/suggest-model.js').as_uri()}';{code}"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_validation(self):
        r = self.js("console.log(JSON.stringify([m.validate({brand:'Roborock',model:'Q Revo MaxV'}).error||'ok',"
                    "m.validate({brand:'Dreame',model:'<script>'}).error,m.validate({brand:'Dreame',model:'go to x.com'}).error,"
                    "m.validate({brand:'Nope',model:'S8'}).error,m.validate({brand:'Dreame',model:'L20',email:'bad'}).error]))")
        self.assertEqual(r, ["ok", "model", "model", "brand", "email"])

    def test_existing_lookup(self):
        r = self.js("const ms=[{slug:'roborock-s8',brand:'Roborock',name:'S8'}];"
                    "console.log(JSON.stringify([m.findExisting(ms,'Roborock','S8')?.slug||null,m.findExisting(ms,'Roborock','S9')?.slug||null]))")
        self.assertEqual(r, ["roborock-s8", None])

    def _post(self, body, env="{GITHUB_TOKEN:'t',GITHUB_REPO:'a/b',ASSETS:{fetch:async()=>new Response('[]')}}"):
        code = ("let calls=[];globalThis.fetch=async(u,i)=>{calls.push(String(u));return (i&&i.method==='POST')?new Response(JSON.stringify({number:1}),{status:201}):new Response('[]')};"
                f"const req=new Request('https://czesciradar.com/api/suggest-model',{{method:'POST',body:JSON.stringify({body})}});"
                f"const r=await m.onRequestPost({{request:req,env:{env}}});"
                "console.log(JSON.stringify({s:r.status,b:await r.json(),calls}))")
        return self.js(code)

    def test_honeypot_creates_no_issue(self):
        r = self._post("{brand:'Dreame',model:'L20',website:'http://spam'}")
        self.assertEqual(r["s"], 200)
        self.assertEqual(r["calls"], [])

    def test_valid_creates_issue_without_email(self):
        r = self._post("{brand:'Dreame',model:'L40 Ultra',email:'a@b.pl',website:''}")
        self.assertEqual(r["b"]["status"], "queued")
        self.assertTrue(any("api.github.com/repos/a/b/issues" in c for c in r["calls"]))

    def test_invalid_rejected(self):
        self.assertEqual(self._post("{brand:'Dreame',model:'x.com/buy'}")["s"], 400)


if __name__ == "__main__":
    unittest.main()
