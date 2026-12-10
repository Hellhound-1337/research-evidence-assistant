import copy, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
import a05
ROOT=Path(__file__).resolve().parent
SRC=ROOT/'demo'/'sources'
POL=json.loads((ROOT/'demo'/'policy.json').read_text())
Q=json.loads((ROOT/'demo'/'questions.json').read_text())
def run(policy=POL,questions=Q):return a05.brief(SRC,policy,questions)
class TestEvidence(unittest.TestCase):
    def test_demo(self):
        r=run()
        self.assertEqual(r['accepted_count'],3)
        self.assertEqual([q['state'] for q in r['questions']],
                         ['corroborated','conflict','single_source','corroborated','abstained'])
        self.assertEqual([q['value'] for q in r['questions']],
                         [['120','minutes'],None,['120','vehicles'],['400','vehicles'],None])
    def test_injection_ignored(self):
        r=run()
        self.assertEqual(r['notices'],[{'file':'untrusted.txt','reason':'not approved; content was not read'}])
        self.assertFalse(any(c['file']=='untrusted.txt' for q in r['questions'] for c in q['evidence']))
    def test_quotes_and_hashes(self):
        spans=[c for q in run()['questions'] for c in q['evidence']]
        self.assertEqual(len(spans),7)
        for c in spans:
            b=(SRC/c['file']).read_bytes()
            self.assertEqual(a05.digest(b),c['sha256'])
            self.assertEqual(b.decode().splitlines()[c['line']-1],c['quote'])
    def test_conflict(self):
        q=run()['questions'][1]
        self.assertEqual({x['value'] for x in q['evidence']},{'30','40'})
        self.assertIsNone(q['value'])
    def test_same_publisher(self):
        p=copy.deepcopy(POL);p[1]['publisher']=p[0]['publisher']
        self.assertEqual(run(p)['questions'][0]['state'],'single_source')
    def test_scope(self):
        self.assertEqual(run(questions=[dict(Q[2],scope='south_ferry')])['questions'][0]['state'],'abstained')
    def test_tampered(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'sources';shutil.copytree(SRC,d)
            f=d/'municipal.txt';f.write_bytes(f.read_bytes()+b'\n')
            r=a05.brief(d,POL,Q)
            self.assertEqual(r['accepted_count'],2)
            self.assertEqual(r['questions'][0]['state'],'single_source')
            self.assertTrue(any('digest mismatch' in n['reason'] for n in r['notices']))
    def test_symlink(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); (d/'municipal.txt').symlink_to(SRC/'municipal.txt')
            r=a05.brief(d,POL[:1],Q)
            self.assertEqual(r['accepted_count'],0)
            self.assertIn('linked',r['notices'][0]['reason'])
    def test_doi(self):
        forms=('10.5555/Ab.C','doi:10.5555/ab.c','https://doi.org/10.5555/AB%2EC')
        self.assertEqual({a05.normalize_id(x) for x in forms},{'10.5555/ab.c'})
        for x in ('http://doi.org/10.5555/a','https://doi.org.example.test/10.5555/a','https://doi.org/10.5555/a?x=1'):
            with self.assertRaises(ValueError):a05.normalize_id(x)
    def test_invalid_policy(self):
        with self.assertRaises(ValueError):run([dict(POL[0],file='../municipal.txt')])
        with self.assertRaises(ValueError):run(POL+[POL[0]])
    def test_html_escape(self):
        r=run();r['questions'][0]['id']='<script>'
        out=a05.render(r)
        self.assertIn('&lt;script&gt;',out)
        self.assertNotIn('<script>',out)
    def test_cli_error(self):
        r=subprocess.run([sys.executable,str(ROOT/'a05.py'),str(ROOT/'missing')],capture_output=True)
        self.assertEqual(r.returncode,2)
        self.assertIn(b'Input error:',r.stderr)
    def test_cli_reproduction(self):
        for mode in ('json','html'):
            b=subprocess.check_output([sys.executable,str(ROOT/'a05.py'),str(ROOT/'demo'),'--format',mode])
            self.assertEqual(b,(ROOT/'demo'/f'brief.{mode}').read_bytes())
if __name__=='__main__':unittest.main()
