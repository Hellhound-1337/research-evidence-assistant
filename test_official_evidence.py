from copy import deepcopy
import json
from hashlib import sha256
from pathlib import Path
import unittest
from xml.sax.saxutils import unescape

import register_catalog as f
import research_catalog as c
import scope_study as s
import workspace_web as w


META=f.SAMPLE.read_bytes()
SRC=s.EPA_STUDY.read_bytes()
SYNTHETIC='Fictional adversarial record: annual PM2.5 level at the original final action was 15.0 ug/m3.'


def fields(scope):
    return dict(s.EPA_DEFAULT,scope=scope)


class OfficialEvidence(unittest.TestCase):
    def test_actual_metadata_attested_but_not_claim(self):
        p=f.parse(META)["payload"]
        self.assertEqual((len(p["records"]),p["provider_reported_total"]),(5,8))
        self.assertEqual(p["records"][0]["id"],"2024-02637")
        self.assertEqual(p["records"][0]["published"],"2024-03-06")
        self.assertEqual(p["records"][0]["citation_url"],"https://www.govinfo.gov/content/pkg/FR-2024-03-06/pdf/2024-02637.pdf")
        result=w.evaluate(dict(source_A="",source_B="",source_C="",catalog=META.decode(),query="particulate matter",metric="annual_pm25",scope="annual_final_2024",ranker="lexical"))
        self.assertEqual(result["claim"]["source_versions"],0)
        self.assertIn("abstain",result["claim"]["status"])
        self.assertTrue(result["catalog"]["matches"])

    def test_rehashed_lookalike_url_fails_closed(self):
        x=f.parse(META); p=x["payload"]
        p["records"][0]["citation_url"]="https://www.govinfo.gov.example.invalid/content/pkg/FR-2024-03-06/pdf/2024-02637.pdf"
        x["payload_sha256"]=c.sha(c.canonical(p))
        with self.assertRaisesRegex(ValueError,"publication citation"):
            f.parse(c.canonical(x))

    def test_historical_scope_vs_scope_blind_conflict(self):
        expected=(("annual_final_2024","9"),("annual_prechange","12"),("proposal_lower","9"),("proposal_upper","10"))
        d=json.loads(SRC)
        docs={x["id"]:x for x in d["docs"]}
        for (scope,value) in expected:
            with self.subTest(scope=scope):
                a=s.evaluate(SRC,fields(scope),epa=True)
                self.assertEqual(a["origin"],s.EPA_ORIGIN)
                self.assertEqual(a["status"],"one-coded-value-not-independent-verification")
                self.assertEqual(a["in_scope"][0]["value"],value)
                self.assertEqual(a["distinct_publisher_labels"],1)
                self.assertEqual(len(a["out_of_scope"]),3)
                for val in a["in_scope"]:
                    for anchor in val["anchors"]:
                        source=docs[anchor["source"]]["text"];begin=anchor["start"];end=anchor["end"]
                        self.assertEqual(source[begin:end],anchor["quote"])
        self.assertEqual(len({x["value"] for x in d["annotations"]}),3) # scope-blind baseline conflates three values
        self.assertEqual(s.evaluate(SRC,fields("current_status"),epa=True)["status"],"abstain-no-exact-scope-annotation")

    def test_synthetic_same_scope_conflict_and_changed_text(self):
        d=json.loads(SRC)
        copy=dict(d["docs"][0],id="fictional-conflict",publisher="fictional",original_sha256=None,text=SYNTHETIC,text_sha256=sha256(SYNTHETIC.encode()).hexdigest())
        d["docs"].append(copy)
        d["annotations"].append(dict(source="fictional-conflict",metric="annual_pm25",scope="annual_final_2024",unit="ug_per_m3",value="15.0",quote=SYNTHETIC,start=0,end=len(SYNTHETIC)))
        a=s.evaluate(c.canonical(d),fields("annual_final_2024"))
        self.assertEqual(a["origin"],s.PROVIDED_ORIGIN)
        self.assertEqual(a["status"],"abstain-same-scope-conflict")
        self.assertEqual({x["value"] for x in a["in_scope"]},{"9","15"})
        d["annotations"][-1]["start"]=1
        with self.assertRaisesRegex(ValueError,"exact source-span offsets"):
            s.evaluate(c.canonical(d),fields("annual_final_2024"))

    def test_bounded_user_query(self):
        with self.assertRaises(ValueError):
            f.query("public terms","2024-03-01","2026-03-20",1)
        with self.assertRaises(ValueError):
            f.query("public\nterms","2024-03-01","2024-03-03",1)
        with self.assertRaises(ValueError):
            f.query("public terms","2024-03-04","2024-03-03",21)


if __name__=="__main__":
    unittest.main()
