"""D-S algebra, conflict, validation and HTTP contract regression tests."""
import itertools
import math
import unittest

from kb_v2.ds_engine import combine, discount, infer_memory


class EvidenceTests(unittest.TestCase):
    def test_vacuous_identity(self):
        result = combine([])
        self.assertEqual(result['mass'], {'yes': 0.0, 'no': 0.0, 'unknown': 1.0})
        self.assertEqual(result['decision'], '待补采')
        self.assertEqual(result['pignistic'], 0.5)

    def test_agreement(self):
        result = combine([{'yes': .6, 'no': 0, 'unknown': .4},
                          {'yes': .7, 'no': 0, 'unknown': .3}])
        self.assertAlmostEqual(result['belief'], .88)
        self.assertAlmostEqual(result['plausibility'], 1)

    def test_known_conflict(self):
        masses = [{'yes': .9, 'no': 0, 'unknown': .1},
                  {'yes': 0, 'no': .9, 'unknown': .1}]
        standard = combine(masses)
        corrected = combine(masses, method='yager')
        self.assertAlmostEqual(standard['conflict'], .81)
        self.assertAlmostEqual(standard['belief'], .09 / .19)
        self.assertAlmostEqual(corrected['mass']['unknown'], .82)
        self.assertEqual(corrected['decision'], '待补采')

    def test_total_conflict_is_not_nan(self):
        masses = [{'yes': 1, 'no': 0, 'unknown': 0},
                  {'yes': 0, 'no': 1, 'unknown': 0}]
        standard = combine(masses)
        self.assertEqual(standard['status'], 'total_conflict')
        self.assertIsNone(standard['pignistic'])
        self.assertEqual(combine(masses, method='yager')['mass']['unknown'], 1)

    def test_discount_moves_mass_to_ignorance(self):
        self.assertEqual(discount({'yes': .8, 'no': .1, 'unknown': .1}, 0),
                         {'yes': 0, 'no': 0, 'unknown': 1})
        result = discount({'yes': .8, 'no': .1, 'unknown': .1}, .5)
        self.assertAlmostEqual(result['yes'], .4)
        self.assertAlmostEqual(result['unknown'], .55)

    def test_all_at_once_yager_is_order_independent(self):
        masses = [{'yes': .8, 'no': 0, 'unknown': .2},
                  {'yes': 0, 'no': .9, 'unknown': .1},
                  {'yes': .5, 'no': .1, 'unknown': .4}]
        expected = combine(masses, method='yager')['mass']
        for order in itertools.permutations(masses):
            for key, value in combine(order, method='yager')['mass'].items():
                self.assertAlmostEqual(value, expected[key])

    def test_invalid_masses(self):
        for mass in [{'yes': -.1, 'no': 0, 'unknown': 1.1},
                     {'yes': .2, 'no': .2, 'unknown': .2},
                     {'yes': math.nan, 'no': 0, 'unknown': 1},
                     {'yes': math.inf, 'no': 0, 'unknown': 0}]:
            with self.assertRaises(ValueError):
                combine([mass])
        with self.assertRaises(ValueError):
            combine([], method='typo')
        for reliability in [-1, 2, math.nan]:
            with self.assertRaises(ValueError):
                discount({'yes': 1, 'no': 0, 'unknown': 0}, reliability)

    def test_many_conflicting_sources_remain_normalized(self):
        masses = [{'yes': .99 if i % 2 else 0,
                   'no': 0 if i % 2 else .99, 'unknown': .01} for i in range(32)]
        for method in ['dempster', 'yager']:
            result = combine(masses, method=method)
            if result['mass']:
                self.assertAlmostEqual(sum(result['mass'].values()), 1)
                self.assertTrue(all(math.isfinite(x) for x in result['mass'].values()))

    def test_unknown_observation_is_not_negative_evidence(self):
        result = infer_memory({})
        self.assertEqual(result['source_count'], 0)
        self.assertEqual(result['robust']['belief'], 0)
        self.assertEqual(result['robust']['plausibility'], 1)
        observed = infer_memory({'E129': False})
        self.assertGreater(observed['robust']['mass']['no'], 0)

    def test_only_supported_independent_sources_are_used(self):
        result = infer_memory({'E91': True, 'E129': True, 'E131': True})
        self.assertEqual(result['source_count'], 2)
        self.assertEqual(len(set(s['source'] for s in result['sources'])), 2)
        self.assertIn('E91', result['ignored_evidences'])
        self.assertFalse(result['calibrated'])

    def test_user_reliability_validation(self):
        with self.assertRaises(ValueError):
            infer_memory({'E129': True}, {'made_up_source': .5})
        with self.assertRaises(ValueError):
            infer_memory({'E129': True}, {'memory_test': 1.1})

    def test_mixed_summary_preserves_rule_and_bayes_semantics(self):
        result = infer_memory({'E129': True, 'E130': True})
        self.assertIn('F58', result['hybrid']['rule_conclusions'])
        self.assertIn('bayes_confidence', result['hybrid'])
        confirmed = infer_memory({'E131': True, 'E132': True, 'E133': True})
        self.assertTrue(confirmed['hybrid']['target_rule_fired'])
        self.assertGreater(confirmed['hybrid']['bayes_confidence'], .5)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from main import app
        cls.client = TestClient(app)

    def test_empty_ds_is_vacuous(self):
        response = self.client.post('/api/chat/ds', json={'evidences': {}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['source_count'], 0)

    def test_invalid_observation_and_reliability(self):
        for payload, expected in [({'evidences': {'E129': 'true'}}, 422),
                                  ({'evidences': {'F59': True}}, 400),
                                  ({'evidences': {'E9999': True}}, 400),
                                  ({'reliabilities': {'memory_test': 2}}, 422),
                                  ({'reliabilities': {'bad': .5}}, 400),
                                  ({'extra': 1}, 422)]:
            self.assertEqual(self.client.post('/api/chat/ds', json=payload).status_code, expected)

    def test_live_algorithm_results(self):
        response = self.client.post('/api/chat/ds', json={'evidences': {'E129': True, 'E131': False}})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['source_count'], 2)
        self.assertGreater(data['robust']['mass']['unknown'], data['standard']['mass']['unknown'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
