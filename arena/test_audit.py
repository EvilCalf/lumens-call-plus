import unittest

from arena.audit import flags, sample


class AuditTest(unittest.TestCase):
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
