import unittest

from arena.branches import cancellation, first_choice_difference, plan, verdict


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.root = dict(step=1, kind='idle', label='End', options=['Activate','End'])
        self.record = dict(responses=[[0,None],[1,7],[2,3]], frames=[self.root])

    def test_original_first_and_deduplicated(self):
        self.assertEqual(plan(self.record,1,[0,1,0]), (self.root,[1,0]))

    def test_invalid_or_missing_alternative(self):
        for options in ([-1],[2],[1]):
            with self.assertRaises(ValueError):
                plan(self.record,1,options)

    def test_ambiguous_original(self):
        self.root['options'].append('End')
        with self.assertRaises(ValueError):
            plan(self.record,1,[])
        self.assertEqual(plan(self.record,1,None), (self.root,[None]))

    def test_missing_prefix(self):
        self.record['responses'].pop(0)
        with self.assertRaises(ValueError):
            plan(self.record,1,None)

    def test_reference_material_menu_and_score(self):
        self.root['kind']='select_unselect'
        self.assertEqual(plan(self.record,1,None), (self.root,[None]))
        root=dict(step=1,team=0,options=['Material','Cancel'])
        natural=dict(root,label='Cancel',scores=[['Material',10],['Cancel',20]])
        reference=dict(root,label='Material',scores=[])
        diff=first_choice_difference([{'actions':[natural]},{'actions':[reference]}],0)
        self.assertTrue(diff['comparable_menu'])
        self.assertEqual(diff['reference_scores'],[10])

    def test_hold_is_not_an_error(self):
        self.assertEqual(verdict([dict(outcome='open',label='End'),
                                  dict(outcome='open',label='Activate')]), 'inconclusive')

    def test_cancel_and_reselect(self):
        root = dict(team=0, turn=5, kind='idle', label='A')
        cancel = dict(team=0, turn=5, kind='select_unselect', label='Cancel', step=226)
        self.assertEqual(cancellation([root, cancel, dict(root,label='B')]),
                         dict(step=226, next_choice='B'))
        self.assertIsNone(cancellation([root, root, cancel, root]))
        self.assertIsNone(cancellation([root, dict(cancel,team=1), root]))

    def test_failed_sample_overrides_apparent_win(self):
        self.assertEqual(verdict([dict(outcome='loss'),dict(outcome='win'),
                                  dict(error='timeout')]), 'incomplete')

    def test_survival_is_not_victory(self):
        self.assertEqual(verdict([dict(outcome='loss'),dict(outcome='open')]),
                         'loss_avoided_within_horizon')
