from datetime import datetime, timezone
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from unittest.mock import patch

import research_catalog as catalog


NOW = datetime(2026, 3, 4, 5, 6, tzinfo=timezone.utc)


def item(doi, title, year=2022):
    return {'DOI':doi, 'title':[title], 'container-title':['Fictional studies'],
            'type':'journal-article', 'published':{'date-parts':[[year]]}, 'abstract':'DO NOT INCLUDE'}


def raw(*items, total=None):
    return json.dumps({'status':'ok', 'message-type':'work-list', 'message':
        {'total-results':len(items) if total is None else total, 'items':list(items)}}).encode()


def make(data, q='public example'):
    return catalog.acquire(q, '2020-01-01', None, 8, download=lambda _:data, clock=lambda: NOW)


class CatalogTest(unittest.TestCase):
    def test_fixed_host_and_encoded_query(self):
        _, url = catalog.query_url('trees & rows=500', '2021-01-01', '2024-12-31', 5)
        parsed = urllib.parse.urlsplit(url)
        self.assertEqual((parsed.scheme, parsed.netloc, parsed.path), ('https','api.crossref.org','/v1/works'))
        self.assertEqual(urllib.parse.parse_qs(parsed.query)['query.bibliographic'], ['trees & rows=500'])
        self.assertEqual(urllib.parse.parse_qs(parsed.query)['rows'], ['5'])
        self.assertNotIn('abstract', url)

    def test_query_bounds(self):
        for args in [('bad\nquery',None,None,3),('x',None,None,2),('study',None,None,21),
                     ('study','2021-02-31',None,4),('study','2024-01-01','2020-01-01',4)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                catalog.query_url(*args)

    def test_deduplication_and_scope(self):
        data = raw(item('10.99999/AbC','Visible'),item('10.99999/abc','Duplicate'),
                   item('bad','unusable'),total=20)
        env = make(data)
        p = env['payload']
        self.assertEqual((p['duplicate_rows'],p['skipped_rows'],p['provider_reported_total']), (1,1,20))
        self.assertEqual(p['raw_sha256'],catalog.sha(data))
        self.assertEqual(p['records'][0]['id'],'10.99999/abc')
        self.assertEqual(p['records'][0]['published'],'2022')
        self.assertEqual(p['records'][0]['citation_url'],'https://doi.org/10.99999/abc')
        self.assertNotIn('DO NOT INCLUDE', repr(env))
        self.assertEqual(p['scope'],'metadata-only')

    def test_empty_is_not_error_but_invalid_not_promoted(self):
        self.assertEqual(make(raw())['payload']['records'],[])
        for bad in (b'{}', raw(item('missing','not usable')), raw(item('10.99999/valid','title'),total=0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                make(bad)

    def test_two_saves_immutable_and_offline_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            env = make(raw(item('10.99999/a','A')))
            first = catalog.save(env, temp)
            old_bytes = first.read_bytes()
            second = catalog.save(make(raw(item('10.99999/b','B'))), temp)
            self.assertNotEqual(first,second)
            self.assertEqual(old_bytes,first.read_bytes())
            with patch('urllib.request.build_opener', side_effect=AssertionError('no network')):
                self.assertEqual(catalog.read_snapshot(first),env)

    def test_expected_link_only_even_with_recomputed_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            env = make(raw(item('10.99999/a','A')))
            env['payload']['records'][0]['citation_url'] = 'javascript:alert(1)'
            env['payload_sha256'] = catalog.sha(catalog.canonical(env['payload']))
            with self.assertRaises(ValueError):
                catalog.read_snapshot(catalog.save(env,temp))

    def test_tampered_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            path = catalog.save(make(raw(item('10.99999/a','A title'))),temp)
            path.write_text(path.read_text().replace('A title','A different title'))
            with self.assertRaisesRegex(ValueError,'integrity'):
                catalog.read_snapshot(path)

    def test_comparison_and_scope(self):
        a = make(raw(item('10.99999/a','A'),item('10.99999/b','B')))
        b = make(raw(item('10.99999/b','Changed B'),item('10.99999/c','C')))
        diff = catalog.compare(a,b)
        self.assertEqual(diff['entered_results'],['10.99999/c'])
        self.assertEqual(diff['left_results'],['10.99999/a'])
        self.assertEqual(diff['metadata_changed'],['10.99999/b'])
        self.assertEqual(diff['shared_ids'],1)
        self.assertIn('not evidence',diff['scope'])
        with self.assertRaises(ValueError):
            catalog.compare(a,make(raw(),q='different topic'))

    def test_html_escapes_catalog_records(self):
        markup = catalog.render(make(raw(item('10.99999/a','<b>Source excerpt</b>'))))
        self.assertIn('&lt;b&gt;Source excerpt&lt;/b&gt;',markup)
        self.assertNotIn('<b>Source excerpt</b>',markup)
        self.assertIn('Bibliographic metadata only.', markup)
        self.assertIn('https://doi.org/10.99999/a', markup)

    def test_title_overlap_preserves_distinct_identifiers(self):
        env = make(raw(item('10.99999/a', 'Study of trees &amp; shade'),
                       item('10.99999/b', 'STUDY of trees & shade'),
                       item('10.99999/c', 'A distinct title about shade')))
        rows = env['payload']['records']
        groups = catalog.candidate_overlaps(rows)
        self.assertEqual(len(rows),3)
        self.assertEqual([[r['id'] for r in g['records']] for g in groups], [['10.99999/a','10.99999/b']])
        markup = catalog.render(env)
        self.assertIn('Possible work-family overlap', markup)
        self.assertIn('Study of trees &amp; shade',markup)
        self.assertNotIn('&amp;amp;', markup)

    def test_cli_replay_in_primary_operator_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            env = make(raw(item('10.99999/a','A')))
            path = catalog.save(env,temp)
            r = subprocess.run([sys.executable,'-B','a05.py','catalog','replay',str(path)],
                cwd=Path(__file__).parent,capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(r.stdout),env)


if __name__ == '__main__':
    unittest.main()
