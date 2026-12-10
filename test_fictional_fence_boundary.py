"""Brand-new synthetic fixture; does not exercise earlier discovery evaluation corpora."""
import hashlib
import unittest

import workspace_web as workbench

EMPTY=dict(source_C='',catalog='',query='kiln dwell',metric='dwell',scope='kiln_north',ranker='lexical')


class FenceEvidenceBoundary(unittest.TestCase):
    def test_trailing_label_does_not_approve_a_quoted_example(self):
        a='Fictional real log\r\nFACT dwell | kiln_north | 37 minutes\r\n'
        b='Examples\n```text\n```annotation\nFACT dwell | kiln_north | 91 minutes\n```\n'
        report=workbench.evaluate(dict(EMPTY,source_A=a,source_B=b))
        self.assertEqual(report['claim']['status'],'one-source-version-only')
        self.assertEqual(report['claim']['source_versions'],1)
        self.assertEqual([v['normalized_value'] for v in report['claim']['values']],['37'])
        self.assertEqual(report['source_hashes']['A'],hashlib.sha256(a.encode()).hexdigest())
        hit=report['claim']['values'][0]['evidence'][0]
        self.assertEqual(hit['quote'],a[hit['start']:hit['end']])
        found=next(x for x in report['discovery_spans'] if '91 minutes' in x['quote'])
        self.assertEqual(found['quote'],b[found['start']:found['end']])
        self.assertEqual(found['claim_boundary'],'fenced-example-not-evidence')
        self.assertIn('Fenced example, not claim evidence.',workbench.markup(report))

    def test_wrong_marker_and_shorter_closer_do_not_release_example(self):
        b=('~~~~text\n````\n~~~\nFACT dwell | kiln_north | 91 minutes\n   ~~~~~ \t\n'
           'FACT dwell | kiln_north | 42 minutes\n')
        result=workbench.evaluate(dict(EMPTY,source_A='',source_B=b))
        self.assertEqual([v['normalized_value'] for v in result['claim']['values']],['42'])
        self.assertEqual(result['claim']['values'][0]['evidence'][0]['line'],6)

    def test_unclosed_example_and_unspecified_scope_abstain(self):
        b='```\n```fake closer\nFACT dwell | kiln_north | 91 minutes'
        result=workbench.evaluate(dict(EMPTY,source_A='',source_B=b))
        self.assertEqual(result['claim']['status'],'abstain-no-exact-typed-claim')
        a='FACT dwell | kiln_south | 37 minutes'
        result=workbench.evaluate(dict(EMPTY,source_A=a,source_B=b))
        self.assertEqual(result['claim']['status'],'abstain-no-exact-typed-claim')

    def test_conservative_opening_tab_cannot_enable_a_claim(self):
        note='\t```example\nFACT dwell | kiln_north | 91 minutes'
        result=workbench.evaluate(dict(EMPTY,source_A='',source_B=note))
        self.assertEqual(result['claim']['status'],'abstain-no-exact-typed-claim')
