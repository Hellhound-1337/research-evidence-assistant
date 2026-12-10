from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from source_register import (add_revision,export,get_source,import_snapshot,open_db,read_input,render)

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/"official"/"usgs-intensity-excerpt.json"

def initial():
    return {"item":"earthquake-intensity","source_id":"usgs.intensity.faq.r1","reason":"initial-record","supersedes":None,"scope":"event-level magnitude"}

class RegisterTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.db=Path(d.name)/"register.sqlite"; self.dir=self.db.parent
        self.con=open_db(self.db);self.addCleanup(self.con.close)
        self.s=read_input(SOURCE)

    def test_import_exact_idempotent_and_immutable(self):
        a=import_snapshot(self.con,self.s)
        self.assertEqual(a["status"],"registered")
        self.assertEqual(import_snapshot(self.con,self.s)["status"],"already_registered")
        with self.assertRaises(ValueError):
            import_snapshot(self.con,{**self.s,"location":"other locator"})
        self.assertEqual(get_source(self.con,self.s["id"])["snapshot_sha256"],a["fingerprint"])

    def test_mismatched_pin_and_bad_domain(self):
        for change in [{"quote":"Made-up text."},{"url":"https://www.usgs.gov.example.net/fake"},{"rights":"unknown"}]:
            with self.assertRaises(ValueError):
                import_snapshot(self.con,{**self.s,**change})

    def test_correction_no_silent_rewrite(self):
        import_snapshot(self.con,self.s)
        a=add_revision(self.con,initial())
        b=add_revision(self.con,{**initial(),"reason":"scope-correction","scope":"location-specific shaking intensity","supersedes":a["fingerprint"]})
        r=export(self.con,"earthquake-intensity")
        self.assertEqual(r["status"],"single_source_quote")
        self.assertEqual(r["current"]["fingerprint"],b["fingerprint"])
        self.assertEqual(r["current"]["citation"]["quote"],self.s["quote"])
        self.assertEqual([x["status"] for x in r["superseded"]],["superseded"])
        self.assertEqual(r["superseded"][0]["scope"],"event-level magnitude")
        self.assertIn("Rights and credit",render(r))

    def test_bad_predecessor_rolls_back(self):
        import_snapshot(self.con,self.s)
        a=add_revision(self.con,initial())
        with self.assertRaises(ValueError):
            add_revision(self.con,{**initial(),"reason":"scope-correction","supersedes":"f"*64})
        self.assertEqual(export(self.con,"earthquake-intensity")["current"]["fingerprint"],a["fingerprint"])

    def test_database_blocks_ordinary_update_and_tamper(self):
        import_snapshot(self.con,self.s);add_revision(self.con,initial())
        with self.assertRaises(sqlite3.DatabaseError):
            with self.con: self.con.execute("UPDATE source_snapshot SET snapshot='{}'")
        with self.con:
            self.con.execute("DROP TRIGGER correction_no_update")
            self.con.execute("UPDATE correction SET event='{}'")
        with self.assertRaises(ValueError): export(self.con,"earthquake-intensity")

    def test_cli_import_correct_export(self):
        def cmd(*x):
            return subprocess.run([sys.executable,"source_register.py","--db",str(self.dir/"cli.db"),*map(str,x)],
                    check=True,capture_output=True,text=True,cwd=ROOT).stdout
        a=json.loads(cmd("import",SOURCE));self.assertEqual(a["status"],"registered")
        p=self.dir/"rev.json";p.write_text(json.dumps(initial()))
        one=json.loads(cmd("revise",p))
        p.write_text(json.dumps({**initial(),"reason":"scope-correction","scope":"location-specific shaking intensity","supersedes":one["fingerprint"]}))
        cmd("revise",p)
        self.assertEqual(json.loads(cmd("export","earthquake-intensity"))["current"]["citation"]["url"],self.s["url"])
        self.assertIn("Superseded",cmd("export","earthquake-intensity","--format","html"))

if __name__=="__main__": unittest.main()

