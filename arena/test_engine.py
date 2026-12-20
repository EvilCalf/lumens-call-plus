import unittest
from unittest.mock import Mock

from arena.engine import reap


class ProcessCleanupTest(unittest.TestCase):
    def test_reaps_child_even_after_stdin_flush_fails(self):
        proc = Mock()
        proc.stdin.close.side_effect = OSError(22, 'Invalid argument')
        reap(proc)
        proc.stdout.close.assert_called_once()
        proc.wait.assert_called_once()
