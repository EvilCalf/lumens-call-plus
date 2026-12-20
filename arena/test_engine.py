import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import patch

from arena.engine import reap, worker_environment


class ProcessCleanupTest(unittest.TestCase):
    def test_reaps_child_even_after_stdin_flush_fails(self):
        proc = Mock()
        proc.stdin.close.side_effect = OSError(22, 'Invalid argument')
        reap(proc)
        proc.stdout.close.assert_called_once()
        proc.wait.assert_called_once()

    def test_production_worker_does_not_inherit_debug_or_game_write_paths(self):
        game=SimpleNamespace(runtime=Path('runtime'),card_db_dir=Path('cards'))
        with patch.dict('os.environ',{'YGO_INPROCESS':'1','YGO_NATIVE_SIM':'0',
                                      'YGO_UPDATE_DIR':'updates','LOCALAPPDATA':'installed'}):
            env=worker_environment(game,Path('mirror'),Path('scratch'))
        self.assertNotIn('YGO_INPROCESS',env)
        self.assertNotIn('YGO_NATIVE_SIM',env)
        self.assertNotIn('YGO_UPDATE_DIR',env)
        self.assertEqual(env['LOCALAPPDATA'],env['TEMP'])
        self.assertEqual(env['LOCALAPPDATA'],'scratch')
        self.assertEqual(env['YGO_ROOT'],'runtime')
