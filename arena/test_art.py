"""Offline tests for the spectator's shared image cache."""
from email.message import Message
from io import BytesIO
from pathlib import Path
import sys
import tempfile
from unittest import TestCase, main
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.art import ArtCache


def image():
    stream = BytesIO(b'\xff\xd8\xffexample\xff\xd9')
    stream.status = 200
    stream.headers = Message()
    stream.headers['Content-Type'] = 'image/jpeg'
    return stream


class CacheTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.cache = ArtCache(Path(folder.name),{1:2})
        self.cache.allowed.add(1)
        mock = patch('arena.art.urlopen')
        self.get = mock.start()
        self.addCleanup(mock.stop)

    def test_only_shown_cards(self):
        self.assertEqual(self.cache.ensure(4),'denied')
        self.get.assert_not_called()

    def test_cache(self):
        self.get.return_value = image()
        for _ in range(2):
            self.assertEqual(self.cache.ensure(1),'ready')
        self.assertEqual(self.cache.path(1).read_bytes(),image().getvalue())
        self.get.assert_called_once()

    def test_alias_on_not_found(self):
        self.get.side_effect = [HTTPError('url',404,'missing',{},None),image()]
        self.assertEqual(self.cache.ensure(1),'ready')
        self.assertEqual(self.cache.path(1).name,'2.jpg')
        self.assertEqual(self.cache.ensure(1),'ready')
        self.assertEqual(self.get.call_count,2)

    def test_offline(self):
        self.get.side_effect = TimeoutError()
        self.assertEqual(self.cache.ensure(1),'retry')
        self.assertEqual(self.cache.ensure(1),'retry')
        self.get.assert_called_once()
        self.assertIsNone(self.cache.path(1))

    def test_rate_limit(self):
        self.get.side_effect = HTTPError('url',429,'slow down',{},None)
        self.cache.allowed.add(2)
        self.assertEqual(self.cache.ensure(1),'retry')
        self.assertEqual(self.cache.ensure(2),'retry')
        self.get.assert_called_once()

    def test_broken(self):
        broken = image()
        broken.truncate(5)
        self.get.return_value = broken
        self.assertEqual(self.cache.ensure(1),'retry')
        self.assertIsNone(self.cache.path(1))


if __name__ == '__main__':
    main()
