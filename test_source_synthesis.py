import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

R=Path(__file__).resolve().parent

class RealSynthesis(unittest.TestCase):
    def cli(self,*args):
        return subprocess.run([sys.executable,"-B",*args],cwd=R,capture_output=True,timeout=5)

    def test_reviewed_sources_selection_and_refusal(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/"demo"
            db=root/"register.sqlite"
            self.assertEqual(self.cli("demo_register.py",str(root)).returncode,0)
            self.assertEqual(self.cli("source_register.py","--db",str(db),"import","official/usgs-magnitude-excerpt.json").returncode,0)
            def synth(*opts):return self.cli("source_synthesis.py","--db",str(db),*opts)
            pin=lambda:hashlib.sha256(db.read_bytes()).hexdigest()
            before=pin()
            all_sources=synth()
            self.assertEqual(all_sources.returncode,0)
            self.assertEqual(all_sources.stdout,synth().stdout)
            result=json.loads(all_sources.stdout)
            self.assertEqual(result["external_actions"],0)
            states={r["claim_id"]:r for r in result["claims"]}
            self.assertEqual(states["intensity-varies"]["state"],"agreement_across_publishers")
            self.assertEqual(states["event-magnitude"]["evidence_publishers"],["NOAA","USGS"])
            self.assertEqual(states["uniform-intensity"]["state"],"rejected_by_reviewed_definitions")
            self.assertEqual(states["uniform-intensity"]["publisher_relationship"],"same_position")
            self.assertEqual(states["site-shaking"]["evidence"],[])
            self.assertEqual(states["site-shaking"]["state"],"withheld_no_support")
            for x in result["sources"]:
                for y in x["snippets"]:
                    self.assertEqual(hashlib.sha256(y["quote"].encode()).hexdigest(),y["quote_sha256"])
            single=json.loads(synth("--source","usgs-intensity","--source","usgs-magnitude","--claim","intensity-varies").stdout)
            self.assertEqual(single["claims"][0]["state"],"supported_by_one_publisher")
            self.assertEqual(single["claims"][0]["evidence_publishers"],["USGS"])
            dup=synth("--source","noaa-jetstream","--source","noaa-jetstream")
            self.assertEqual((dup.returncode,dup.stdout),(2,b""))
            self.assertEqual(synth("--format","html").returncode,0)
            self.assertEqual(pin(),before)
