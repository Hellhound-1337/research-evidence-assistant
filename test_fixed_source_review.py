from pathlib import Path
import hashlib,json,subprocess,sys,tempfile,unittest
from urllib.request import Request
import fixed_source_review as f

R=Path(__file__).resolve().parent


class FixedCitation(unittest.TestCase):
    def test_html_requires_heading_and_visible_matching_quote(self):
        doc=f.expected("usgs-intensity")
        q=doc["snippets"][0]["quote"]
        title=doc["title"]
        f.check_page(f"<h1>{title}</h1><li>{q}</li>".encode(),doc)
        for raw in (f"<h1>Wrong site</h1><li>{q}</li>",
                    f"<h1>{title}</h1><script>{q}</script><p>Different wording.</p>"):
            with self.assertRaises(ValueError):f.check_page(raw.encode(),doc)
        self.assertIsNone(f.NoRedirect().redirect_request(Request(doc["url"]),None,302,"",{},"https://external.invalid"))

    def test_supervised_real_cli_no_mutation_and_negative_proofs(self):
        def cli(*a):
            return subprocess.run([sys.executable,"-B",*a],cwd=R,capture_output=True,timeout=5)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            db=root/"db"/"register.sqlite"
            self.assertEqual(cli("demo_register.py",str(db.parent)).returncode,0)
            self.assertEqual(cli("source_register.py","--db",str(db),"import","official/usgs-magnitude-excerpt.json").returncode,0)
            pin=hashlib.sha256(db.read_bytes()).hexdigest()
            spec=f.expected("noaa-jetstream")
            packet={k:spec[k] for k in ("url","title","publisher","snippets")}
            packet.update(retrieved_utc="2024-01-01T00:00:00+00:00",connector_reference="web:synthetic-test-only")
            infile=root/"source.json"
            infile.write_bytes(f.canon({**packet,"publisher":"Wrong publisher"}))
            out=root/"candidate.json"
            cmd=("fixed_source_review.py","import","noaa-jetstream","--observed",str(infile),"--out",str(out))
            self.assertEqual(cli(*cmd).returncode,2)
            self.assertFalse(out.exists())
            infile.write_bytes(f.canon(packet))
            valid=cli(*cmd)
            self.assertEqual(valid.returncode,0)
            receipt=root/"receipt.json"
            admit=("fixed_source_review.py","admit","--candidate",str(out),"--out",str(receipt),"--expect-sha256")
            self.assertEqual(cli(*admit,"0"*64).returncode,2)
            self.assertFalse(receipt.exists())
            self.assertEqual(cli(*admit,valid.stdout.decode().strip()).returncode,0)
            run=("fixed_source_review.py","report","--db",str(db),"--source","noaa-jetstream",
                 "--source","usgs-intensity","--claim","site-shaking","--receipt",str(receipt))
            r=json.loads(cli(*run).stdout)
            self.assertEqual(r["claims"][0]["state"],"withheld_no_support")
            self.assertEqual(r["additional_source_observations"]["noaa-jetstream"]["mode"],"operator_connector_import")
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),pin)

    def test_direct_proof_positive_missing_and_changed_bytes(self):
        def cli(*opts):
            return subprocess.run([sys.executable,"-B","fixed_source_review.py",*map(str,opts)],cwd=R,capture_output=True,timeout=5)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            db=root/"register"/"register.sqlite"
            subprocess.run([sys.executable,"-B","demo_register.py",str(db.parent)],cwd=R,check=True,timeout=5)
            spec=f.expected("usgs-intensity")
            # Offline positive control: exact known HTML bytes, explicitly not a real HTTPS response.
            raw=f'<h1>{spec["title"]}</h1><li>{spec["snippets"][0]["quote"]}</li>'.encode()
            file=root/"local-proof.html"
            file.write_bytes(raw)
            cand=f.candidate(spec,"fixed_https","2024-01-01T00:00:00+00:00",f.sha(raw),len(raw),None)
            path=root/"candidate.json"
            path.write_bytes(f.canon(cand))
            base=("admit","--candidate",path,"--expect-sha256",f.sha(f.canon(cand)))
            recorded=root/"recorded.json"
            result=cli(*base,"--out",recorded)
            self.assertEqual(result.returncode,0)
            self.assertEqual(json.loads(recorded.read_bytes())["decision"],"approved_as_unverified_recorded_observation")
            proof=root/"proof.json"
            self.assertEqual(cli(*base,"--raw",file,"--out",proof).returncode,0)
            self.assertEqual(json.loads(proof.read_bytes())["decision"],"approved_as_raw_reconciled_observation")
            opts=("report","--db",db,"--source","usgs-intensity","--receipt",proof)
            get=lambda r:json.loads(r.stdout)["additional_source_observations"]["usgs-intensity"]
            self.assertEqual(get(cli(*opts))["mode"],"fixed_https_recorded_only")
            self.assertEqual(get(cli(*opts,"--raw",f"usgs-intensity={file}"))["mode"],"fixed_https_raw_bytes_reconciled")
            file.write_bytes(raw.replace(b"Intensity",b"Wrongness",1))
            for r in (cli(*base,"--raw",file,"--out",root/"changed.json"),cli(*opts,"--raw",f"usgs-intensity={file}")):
                self.assertEqual((r.returncode,r.stdout),(2,b""))
            file.unlink()
            self.assertEqual(cli(*opts,"--raw",f"usgs-intensity={file}").returncode,2)
            changed=b"<h1>wrong</h1><li>unrelated</li>"
            file.write_bytes(changed)
            invented={**cand,"evidence_sha256":f.sha(changed),"evidence_bytes":len(changed)}
            with self.assertRaises(ValueError):f.admit(invented,f.sha(f.canon(invented)),file)
