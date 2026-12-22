import unittest

from arena.audit import flags, losses, sample
from arena.replay import divergence



class AuditTest(unittest.TestCase):
    def test_decision_time_flag(self):
        frame = dict(team=0,turn=1,active=0,phase='main1',label='Activate Test',
                     sides=[{},{}],scores=[])
        for ms in (10585,29999,30000):
            self.assertEqual(flags([dict(frame,ms=ms)]),[])
        self.assertEqual(flags([dict(frame,ms=30001)])[0]['tags'],['decision_over_30s'])

    def test_fallback_flag_skips_expected_shortcuts(self):
        frame = dict(team=0,turn=1,active=0,phase='main1',label='Activate Test',ms=0,
                     sides=[{},{}],scores=[],source='fallback')
        for reason in ('single_option','not_searched',None):
            self.assertEqual(flags([dict(frame,reason=reason)]),[])
        self.assertEqual(flags([dict(frame,reason='no_result')])[0]['tags'],['fallback_no_result'])

    def test_sample_is_stable_and_prioritizes_errors(self):
        rows = [(dict(id=str(i)),dict(status='error' if i==4 else 'finished',ms=[[i],[]]))
                for i in range(5)]
        selected = sample(rows,2,1,142)
        self.assertEqual(selected,sample(list(reversed(rows)),2,1,142))
        self.assertEqual([(g['id'],s) for g,_,s in selected][-1],('4','risk'))
        self.assertEqual(len({g['id'] for g,_,_ in selected}),3)

    def test_losses_keep_only_finished_candidate_defeats(self):
        rows = [(dict(id='b',seat=0),dict(status='finished',winner=1)),
                (dict(id='a',seat=1),dict(status='finished',winner=0)),
                (dict(id='c',seat=0),dict(status='finished',winner=0)),
                (dict(id='d',seat=0),dict(status='finished',winner=2)),
                (dict(id='e',seat=0),dict(status='timeout',winner=None))]
        self.assertEqual([(g['id'],s) for g,_,s in losses(rows)],[('a','loss'),('b','loss')])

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

    def test_replay_reports_first_board_difference(self):
        side=dict(lp=8000,deck=30,hand=[[1,'A']],monsters=[],grave=[])
        board=dict(team=0,turn=1,phase='main1',active=0,chain=[],sides=[side,dict(side)])
        recorded=[dict(board,step=0,label='Summon A',ms=900,scores=[['Summon A',3]]),
                  dict(board,step=2,label='End the turn',sides=[dict(side,hand=[]),side]),
                  dict(board,team=-1,label='end')]
        replayed=[dict(f,label='replay',ms=0,scores=[]) for f in recorded[:2]]
        self.assertIsNone(divergence(recorded,replayed,2))
        replayed[1]['sides']=[dict(side,hand=[],grave=[[1,'A']]),side]
        self.assertEqual(divergence(recorded,replayed,2)['field'],'sides[0].grave')
        self.assertIsNone(divergence(recorded,replayed,1))
        self.assertEqual(divergence(recorded,replayed[:1],2),
                         dict(step=2,field='missing',label='End the turn'))
        self.assertEqual(divergence(recorded,[dict(replayed[0],phase='battle')],2)['field'],'phase')

