import unittest

from arena.perf_search import summarize


class SearchProfileTest(unittest.TestCase):
    def test_separate_first_search_and_warm_search(self):
        def frame(team, ms, jobs):
            return dict(team=team,ms=ms,batches=[(jobs,jobs)] if jobs else [],
                        profile=dict(ns={'snapshot':ms*250000,'search_other':ms*750000},
                                     counts={'complete':jobs,'snapshot':jobs}))
        result = summarize([frame(0,0,0),frame(0,1000,10),
                            frame(1,500,4),frame(0,250,5)])
        self.assertEqual(result['first_search_ms'],{0:1000,1:500})
        self.assertEqual(result['warm_p95_ms'],250)
        self.assertEqual(result['warm_complete_per_search_s'],20)
        self.assertEqual(result['exclusive_pct'],{'search_other':75,'snapshot':25})
        self.assertEqual(result['attempted'],19)

    def test_no_search_has_no_throughput(self):
        result = summarize([])
        self.assertEqual(result['attempted'],0)
        self.assertIsNone(result['p95_ms'])
        self.assertIsNone(result['complete_per_search_s'])
