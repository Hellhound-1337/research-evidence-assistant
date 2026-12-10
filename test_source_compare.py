from pathlib import Path
import hashlib,json,subprocess,sys,tempfile,unittest
R=Path(__file__).resolve().parent
class Workflow(unittest.TestCase):
 def test_review_gate_correction_and_read_only_export(self):
    with tempfile.TemporaryDirectory() as tmp:
      t=Path(tmp); db=t/"register.sqlite"; rev=t/"operator.json"
      def run(script,*a,rc=0):
        p=subprocess.run([sys.executable,"-B",script,"--db",str(db),*map(str,a)],cwd=R,text=True,capture_output=True,timeout=10)
        self.assertEqual(p.returncode,rc,p.stderr);return p.stdout
      run("source_compare.py",rc=2);self.assertFalse(db.exists())
      run("source_register.py","import","official/usgs-intensity-excerpt.json")
      payload={"item":"earthquake-intensity","source_id":"usgs.intensity.faq.r1","reason":"initial-record","supersedes":None,"scope":"event-level magnitude"}
      rev.write_text(json.dumps(payload)); old=json.loads(run("source_register.py","revise",rev))["fingerprint"]
      x=json.loads(run("source_compare.py",rc=3));self.assertEqual(x["claims"],[])
      payload.update(scope="location-specific shaking intensity",reason="scope-correction",supersedes=old)
      rev.write_text(json.dumps(payload));run("source_register.py","revise",rev)
      run("source_compare.py",rc=2)
      altered=json.loads((R/"official/usgs-magnitude-excerpt.json").read_text()); altered["location"]="changed"
      rev.write_text(json.dumps(altered))
      with tempfile.TemporaryDirectory() as t2:
       db_copy=Path(t2)/"copy.sqlite";db_copy.write_bytes(db.read_bytes())
       subprocess.run([sys.executable,"-B","source_register.py","--db",str(db_copy),"import",str(rev)],cwd=R,check=True,capture_output=True)
       self.assertEqual(subprocess.run([sys.executable,"-B","source_compare.py","--db",str(db_copy)],cwd=R,capture_output=True).returncode,2)
      run("source_register.py","import","official/usgs-magnitude-excerpt.json")
      before=(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns)
      x=json.loads(run("source_compare.py"));html=run("source_compare.py","--format","html")
      self.assertEqual(before,(hashlib.sha256(db.read_bytes()).hexdigest(),db.stat().st_mtime_ns))
      self.assertEqual(x["superseded"],[old]);self.assertEqual(len(x["citations"]),2)
      self.assertEqual([c["status"] for c in x["claims"]],["supported_in_scope","supported_in_scope","not_entailed"])
      self.assertEqual(x["claims"][-1]["refs"],[]);self.assertIn("one publisher",html)
      self.assertEqual(json.loads(run("source_register.py","export","earthquake-intensity"))["status"],"single_source_quote")
