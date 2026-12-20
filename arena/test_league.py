import sqlite3
import unittest

from arena.league import encode, plan, report, schedule


class LeagueTest(unittest.TestCase):
    def test_balanced_and_reproducible(self):
        for n in (100,101):
            ids = list(map(str, range(n)))
            games = list(schedule(ids, 2, 42))
            self.assertEqual(games, list(schedule(reversed(ids), 2, 42)))
            self.assertEqual(len(games), 8*(n//2))
            self.assertEqual({d for g in games for d in g['decks']}, set(ids))
            pairs = set()
            for index in range(0, len(games), 4):
                block = games[index:index+4]
                self.assertEqual(len({g['seed'] for g in block}), 1)
                pair = frozenset(block[0]['decks'])
                self.assertNotIn(pair, pairs)
                pairs.add(pair)
                self.assertEqual({(g['decks'][g['seat']],g['seat']) for g in block},
                                 {(deck,seat) for deck in pair for seat in (0,1)})

    def test_resume_and_exclude_aborts(self):
        with sqlite3.connect(':memory:') as db:
            games = list(schedule(('a','b','c','d'),1,42))
            plan(db, {'version':1}, games)
            for i,g in enumerate(games[:5]):
                result = dict(status='finished' if i<4 else 'timeout',
                              winner=g['seat'], ms=[[1],[2]])
                with db:
                    db.execute('UPDATE games SET result=? WHERE id=?',(encode(result),g['id']))
            plan(db, {'version':1}, games)
            result = report(db)
            self.assertEqual(result['status'], {'finished':4,'timeout':1,'pending':3})
            self.assertEqual(result['complete_blocks'],1)
            self.assertEqual(result['paired_score'],1)
            self.assertEqual(result['latency']['candidate']['p95_ms'],2)
            with self.assertRaisesRegex(ValueError,'inputs changed'):
                plan(db, {'version':2}, games)


if __name__ == '__main__':
    unittest.main()
