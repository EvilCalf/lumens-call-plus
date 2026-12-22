import unittest

from arena.perf_search import summarize


class SearchProfileTest(unittest.TestCase):
    def test_trace_is_already_in_search_time(self):
        frame = dict(team=0, ms=100, batches=[(1,1)],
                     profile=dict(ns={'core_progress':100000000}, counts={'complete':1},
                                  trace_ns=40000000))
        result = summarize([frame, frame])
        self.assertEqual(result['trace_inclusive_seconds'], 0.08)
        self.assertEqual(result['search_seconds'], 0.2)
        self.assertEqual(result['complete_per_search_s'], 10)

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

    def test_errors_are_grouped_without_counting_attempts_twice(self):
        def frame(errors):
            return dict(team=0, ms=1, batches=[(2,2)],
                        profile=dict(ns={'search':1000000000}, counts={'error':2}, errors=errors,
                                     error_ns={k:n*100000000 for k,n in errors.items()}))
        result = summarize([frame({'continuation mismatch':2}),
                            frame({'continuation mismatch':1,'missing state':1})])
        self.assertEqual(result['errors'], {'continuation mismatch':3,'missing state':1})
        self.assertEqual(result['attempted'], 4)
        self.assertEqual(result['error_seconds'], {'continuation mismatch':0.3,'missing state':0.1})
        self.assertEqual(result['search_seconds'], 2)

    def test_no_search_has_no_throughput(self):
        result = summarize([])
        self.assertEqual(result['attempted'],0)
        self.assertIsNone(result['p95_ms'])
        self.assertIsNone(result['complete_per_search_s'])
