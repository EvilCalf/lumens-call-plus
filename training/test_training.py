import unittest, struct, sys
from pathlib import Path
from types import SimpleNamespace as Obj
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sum_prompt import choose_sum
from game_policy import choose
from update import cpu

def message(mode,target,lo,hi,required,optional):
    def group(values):
        return struct.pack('<I',len(values))+b''.join(
            struct.pack('<14xHH',a,b) for a,b in values)
    return struct.pack('<BBBIII',23,0,mode,target,lo,hi)+group(required)+group(optional)

class Tests(unittest.TestCase):
    def test_exact(self):
        msg=message(0,8,1,1,[(2,0)],[(3,0),(4,6)])
        self.assertEqual(struct.unpack('<III',choose_sum(msg)),(0,1,1))

    def test_at_least(self):
        msg=message(1,8,0,0,[],[(3,0),(10,0),(4,0)])
        self.assertEqual(struct.unpack('<III',choose_sum(msg)),(0,1,1))

    def test_impossible(self):
        with self.assertRaises(ValueError):
            choose_sum(message(0,8,1,1,[],[(1,0)]))

    def test_gradient(self):
        grad=cpu([([['a'],['b']],0,1)],{})
        self.assertEqual(grad,{'a':0.5,'b':-0.5})

    def test_host(self):
        r=Obj(kind='idle',phase='main1',duelist=1,turn=2,
              view=dict(duelists=[dict(team=0),dict(team=1,hand=[1,2])],
                        team_lp=[8000,6000],sides=[dict(monsters=[]),dict(monsters=[])]),
              options=[Obj(kind=k,details={},id=k) for k in ['summon','end_turn']])
        self.assertEqual(choose(r,{'summon/5/True':1}),'summon')
        self.assertIsNone(choose(r,{}))
        r.kind='chain'
        self.assertIsNone(choose(r,{'summon':1}))

if __name__=='__main__':
    unittest.main()
