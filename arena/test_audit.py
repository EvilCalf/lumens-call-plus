import unittest

from arena.audit import flags, sample


class AuditTest(unittest.TestCase):
    def test_decision_time_flag(self):
        frame = dict(team=0,turn=1,active=0,phase='main1',label='Activate Test',
                     sides=[{},{}],scores=[])
        for ms in (10585,29999,30000):
            self.assertEqual(flags([dict(frame,ms=ms)]),[])
        self.assertEqual(flags([dict(frame,ms=30001)])[0]['tags'],['decision_over_30s'])

    def test_sample_is_stable_and_prioritizes_errors(self):
        rows = [(dict(id=str(i)),dict(status='error' if i==4 else 'finished',ms=[[i],[]]))
                for i in range(5)]
        selected = sample(rows,2,1,142)
        self.assertEqual(selected,sample(list(reversed(rows)),2,1,142))
        self.assertEqual([(g['id'],s) for g,_,s in selected][-1],('4','risk'))
        self.assertEqual(len({g['id'] for g,_,_ in selected}),3)

    def test_flags_require_evidence_and_do_not_label_an_error(self):
        own = dict(monsters=[[1,'Test',1800,0,'attack',False,0,False]],extra=0)
        empty = dict(monsters=[],extra=0)
        frame = dict(team=0,turn=3,active=0,phase='main1',label='End the turn',ms=0,
                     sides=[own,empty],scores=[['Enter the Battle Phase',100]])
        self.assertEqual(flags([frame])[0]['tags'],['passed_open_battle'])
        self.assertEqual(flags([dict(frame,scores=[])]),[])
        after = dict(frame,team=1,sides=[dict(empty,extra=1),empty])
        self.assertEqual(flags([dict(frame,label='Activate Test'),after])[0]['tags'],
                         ['own_field_emptied_extra_return'])

    def test_review_marks_only_visible_alternatives_and_same_board_retries(self):
        own=dict(monsters=[[1,'A'],[2,'B']],hand=[],deck=20,extra=2)
        frame=dict(team=0,turn=1,active=0,phase='main1',label='Special Summon C',ms=5,
                   sides=[own,dict(monsters=[])],scores=[])
        cancel=dict(frame,label='Cancel')
        self.assertEqual(flags([frame,cancel,frame])[0]['tags'],['retry_canceled_summon'])
        self.assertFalse(flags([frame,cancel,dict(frame,turn=3)]))
        after=dict(frame,sides=[dict(own,deck=19,hand=[[3,'D']]),frame['sides'][1]],label='End the turn')
        self.assertFalse(flags([frame,after]))
        after['scores']=[['Special Summon C',2],['Activate D',1]]
        self.assertEqual(flags([frame,after])[0]['tags'],['ended_with_summon','unused_new_card'])
