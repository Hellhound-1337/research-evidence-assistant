import base64
from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.parse import urlencode,urlsplit

import relevance
import research_catalog
import workspace_web as w

ROOT=Path(__file__).resolve().parent

# Author-labeled small held-out discovery cohort; never used by relevance.fit.
HELD_OUT=(
    ('rain garden sensor notes',('rain rain rain sensor notes garden edit tags','rain garden sensor notes record dry periods','local schedule'),1),
    ('evening ridership audit',('evening ridership audit compared weekday counts','ridership ridership audit evening links', 'station opening hours'),0),
    ('orchard water meter',('orchard orchard water meter meter footer tag','orchard water meter confirms the reading','orchard monthly logs'),1),
    ('outdoor event permit',('the outdoor permit covers events at the river','outdoor event permit optional example template','permit fees annual summary'),0),
    ('shelter exit drill',('evacuation drill uses shelter exit B','unrelated events','shelter shelter exit drill drill click title'),0),
    ('utility cost audit',('utility cost audit includes quarterly statements','annual retrospective with utility totals','cost utility cost audit audit news templates'),0),
)
SEED={'source_A':'Fictional café report\r\nFACT cooling | grove | 0.5 hours\r\n',
      'source_B':'Fictional branch records\nFACT cooling | grove | 38 minutes\n',
      'source_C':'Fictional glossary\n```text\nFACT cooling | grove | 14 minutes\n```\n',
      'catalog':'','query':'cooling grove','metric':'cooling','scope':'grove','ranker':'lexical'}


def fixture_catalog():
    inner={'schema':research_catalog.SCHEMA,'scope':'metadata-only','retrieved_at_utc':'2026-01-07T12:00:00Z',
           'raw_sha256':'d'*64,'query':{'text':'cooling grove'},'records':[
               {'id':'10.99999/test','title':'Cooling grove fixture placeholder',
                'citation_url':'https://doi.org/10.99999/test'}]}
    return json.dumps({'payload':inner,'payload_sha256':research_catalog.sha(research_catalog.canonical(inner))})


class WorkspaceTests(unittest.TestCase):
    def test_typed_conflict_and_precise_original_quotes(self):
        r=w.evaluate(SEED)
        self.assertEqual(r['claim']['status'],'abstain-explicit-conflict')
        self.assertEqual([x['normalized_value'] for x in r['claim']['values']],['30','38'])
        self.assertEqual(r['source_hashes']['A'],hashlib.sha256(SEED['source_A'].encode()).hexdigest())
        for v in r['claim']['values']:
            for c in v['evidence']:
                self.assertEqual(c['quote'],SEED['source_'+c['source']][c['start']:c['end']])
        self.assertIn('14 minutes',r['discovery_spans'][-1]['quote'])
        self.assertEqual(r['synthesis'],'unavailable-not-executed')

    def test_metadata_and_prose_never_supply_a_typed_claim(self):
        r=w.evaluate(dict(SEED,source_A='Narrative reports cooling grove by 30 minutes.',source_B='',source_C='',catalog=fixture_catalog()))
        self.assertEqual(r['claim']['status'],'abstain-no-exact-typed-claim')
        self.assertEqual(r['catalog']['matches'][0]['id'],'10.99999/test')
        self.assertEqual(r['catalog']['total_saved'],1)
        with self.assertRaises(w.InputError):
            w.evaluate(dict(SEED,catalog=fixture_catalog().replace('placeholder','altered')))

    def test_byte_identical_sources_not_claimed_independent(self):
        r=w.evaluate(dict(SEED,source_B=SEED['source_A'],source_C=''))
        self.assertEqual(r['claim']['status'],'one-source-version-only')
        self.assertEqual(r['claim']['source_versions'],1)

    def test_genuine_fixed_fit_and_new_nontrivial_rank_eval(self):
        self.assertEqual(relevance.fit(),relevance.WEIGHTS)
        self.assertTrue(any(abs(a)>0.001 for a in relevance.WEIGHTS))
        outcomes={}
        for mode in ('lexical','learned'):
            ranks=[relevance.rank(q,rows,mode).index(expected)+1 for q,rows,expected in HELD_OUT]
            outcomes[mode]=(sum(rank==1 for rank in ranks),sum(1/r for r in ranks)/len(ranks))
            self.assertEqual(len(ranks),6)
        self.assertEqual(outcomes['lexical'],(0,0.5))
        self.assertEqual(outcomes['learned'],(2,2/3))

    def test_actual_operator_entry_encoded_input_export_and_rejection(self):
        with subprocess.Popen([sys.executable,'-B','a05.py','workspace','--port','0'],cwd=ROOT,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as proc:
            try:
                url=next(s for s in proc.stdout.readline().split() if s.startswith('http://')).rstrip('/')
                port=urlsplit(url).port
                def request(path,fields=None):
                    with closing(http.client.HTTPConnection('127.0.0.1',port,timeout=3)) as c:
                        c.request('POST' if fields is not None else 'GET',path,urlencode(fields) if fields is not None else None,
                                  {'Origin':url,'Content-Type':'application/x-www-form-urlencoded'})
                        r=c.getresponse();return r.status,dict(r.getheaders()),r.read().decode()
                self.assertIn('Research evidence workspace',request('/')[2])
                data=dict(SEED,catalog=fixture_catalog(),attest='approved',output='json',transport='utf8-base64')
                for k in ('source_A','source_B','source_C','catalog'):
                    data[k]=base64.b64encode(data[k].encode()).decode()
                ok,h,txt=request('/review',data)
                self.assertEqual(ok,200);self.assertEqual(h['Cache-Control'],'no-store')
                self.assertEqual(h['Content-Disposition'],'attachment; filename="A05-private-research-audit.json"')
                r=json.loads(txt)
                self.assertEqual(r['source_hashes']['A'],hashlib.sha256(SEED['source_A'].encode()).hexdigest())
                self.assertIn('not source text',r['catalog']['source'])
                ok,_,html=request('/review',dict(data,source_A='reject-private-canary'))
                self.assertEqual(ok,422);self.assertNotIn('reject-private-canary',html)
            finally:
                proc.terminate();proc.wait(timeout=4)
