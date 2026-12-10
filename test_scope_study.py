import copy
import json
import unittest

import scope_study as study


class ScopeStudyTest(unittest.TestCase):
    def test_real_scope_excludes_one_tide_counterexample_without_overstating(self):
        raw=study.STUDY.read_bytes()
        result=study.evaluate(raw,study.DEFAULT)
        self.assertEqual(result['status'],'one-coded-value-not-independent-verification')
        self.assertEqual(result['in_scope'][0]['value'],'2')
        self.assertEqual({a['scope'] for a in result['out_of_scope']},{'some_places','most_coastal'})
        self.assertEqual(result['distinct_publisher_labels'],1)
        self.assertEqual(len(result['documents']),2)
        self.assertEqual(result['inference'],'unavailable-not-executed')
        filtered=study.evaluate(raw,dict(study.DEFAULT,source='high-tide'))
        self.assertEqual(filtered['status'],'abstain-no-exact-scope-annotation')
        self.assertEqual({a['source'] for a in filtered['out_of_scope']},{'high-tide'})
        one=study.evaluate(raw,dict(study.DEFAULT,source='high-tide',scope='some_places'))
        self.assertEqual(one['in_scope'][0]['value'],'1')

    def test_exact_offsets_and_not_the_same_claim(self):
        raw=study.STUDY.read_bytes()
        packet=study.packet(raw)
        docs={d['id']:d['text'] for d in packet['docs']}
        for a in packet['annotations']:
            self.assertEqual(docs[a['source']][a['start']:a['end']],a['quote'])
        revised=copy.deepcopy(packet)
        revised['annotations'][0]['end']-=1
        with self.assertRaisesRegex(ValueError,'exact source-span'):
            study.packet(json.dumps(revised).encode())
        revised=copy.deepcopy(packet)
        revised['docs'][0]['text']+='silent revision'
        with self.assertRaisesRegex(ValueError,'identity'):
            study.packet(json.dumps(revised).encode())

    def test_counter_value_if_same_scope_is_abstention(self):
        # Fictional scope reassignment for a negative test, not a NOAA interpretation.
        pkt=study.packet(study.STUDY.read_bytes())
        pkt['annotations'][-1]['scope']='coastal_general'
        report=study.evaluate(json.dumps(pkt).encode(),study.DEFAULT)
        self.assertEqual(report['status'],'abstain-same-scope-conflict')
        self.assertEqual([x['value'] for x in report['in_scope']],['1','2'])
        pkt['annotations'][-1]['unit']='meters'
        report=study.evaluate(json.dumps(pkt).encode(),study.DEFAULT)
        self.assertEqual(report['status'],'abstain-incompatible-units')


class ScopeAttributionTest(unittest.TestCase):
    def test_bundled_and_operator_origin_are_distinct_even_for_same_bytes(self):
        raw=study.STUDY.read_bytes()
        builtin=study.evaluate(raw,study.DEFAULT,built_in=True)
        self.assertEqual(builtin['origin'],study.BUNDLED_ORIGIN)
        self.assertEqual(builtin['study_sha256'],study.PINNED_SHA256)
        self.assertEqual(builtin['documents'][0]['original_sha256'],
                         '1ec77a0435ea74dfb0ba58567595884098b79c00fa73d73e86b0050aec7c81d1')
        pasted=study.evaluate(raw,study.DEFAULT)
        self.assertEqual(pasted['origin'],study.PROVIDED_ORIGIN)
        self.assertIn('not live source authentication',pasted['integrity_note'])
        with self.assertRaisesRegex(ValueError,'differs from its pinned receipt'):
            study.evaluate(raw+b' ',study.DEFAULT,built_in=True)
