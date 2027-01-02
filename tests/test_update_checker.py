"""Тесты проверки версий и расписания автопроверки."""

import unittest
from datetime import datetime, timedelta

from unittest import mock

from src.utils import update_checker
from src.utils.update_checker import is_newer, parse_version, should_check_for_update


class UpdateCheckerTest(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(parse_version('v1.2.3'), (1, 2, 3))
        self.assertEqual(parse_version(''), (0,))

    def test_is_newer(self):
        self.assertTrue(is_newer('v1.3.0', '1.2.2'))
        self.assertFalse(is_newer('v1.2.2', '1.2.2'))
        self.assertFalse(is_newer('v1.2.1', '1.2.2'))
        self.assertTrue(is_newer('v1.10.0', '1.9.9'))

    def test_repository_tags_fallback(self):
        class FakeResponse:
            def __init__(self, status, data):
                self.status_code = status
                self._data = data
            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError('http error')
            def json(self):
                return self._data

        def fake_get(url, **kwargs):
            if url.endswith('/releases/latest'):
                return FakeResponse(404, {})
            return FakeResponse(200, [
                {'name': 'v1.3.0', 'commit': {'html_url': 'https://example/old'}},
                {'name': 'v1.4.0', 'commit': {'html_url': 'https://example/new'}},
            ])

        with mock.patch.object(update_checker.requests, 'get', side_effect=fake_get):
            info = update_checker.check_latest_release()
        self.assertEqual(info['tag'], 'v1.4.0')
        self.assertEqual(info['url'], 'https://example/new')

    def test_should_check_for_update(self):
        now = datetime(2026, 12, 31, 12, 0, 0)
        self.assertTrue(should_check_for_update('', now))
        self.assertTrue(should_check_for_update(None, now))
        self.assertTrue(should_check_for_update('bad-date', now))
        self.assertTrue(should_check_for_update(
            (now - timedelta(hours=25)).isoformat(), now))
        self.assertFalse(should_check_for_update(
            (now - timedelta(hours=23)).isoformat(), now))
        self.assertFalse(should_check_for_update(
            (now - timedelta(minutes=5)).isoformat(), now))


if __name__ == '__main__':
    unittest.main()
