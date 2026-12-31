"""Тесты HTTP-клиентов (Power BI и PBIRS) с моками сети и кэша."""

import sys
import unittest
from unittest import mock

import requests

from src.core.powerbi_client import APIRequestError, PowerBIClient
from src.core.powerbi_report_server_client import (
    APIRequestError as PBIRSAPIError,
    PowerBIReportServerClient,
)
from src.utils import http_retry
from src.utils.http_retry import check_host_available, friendly_http_error
from src.utils.ttl_cache import TTLCache


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else (
            '' if payload is None else str(payload)
        )
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def head(self, url, timeout=None, allow_redirects=True):
        return self.request('HEAD', url)


class FriendlyErrorTest(unittest.TestCase):
    def test_hints(self):
        self.assertIn('Доступ запрещён', friendly_http_error(403, 'nope'))
        self.assertIn('войти заново', friendly_http_error(401))
        self.assertIn('Слишком много запросов', friendly_http_error(429))
        self.assertIn('временно недоступен', friendly_http_error(503))
        self.assertIn('Ответ сервера: bad', friendly_http_error(500, 'bad'))

    def test_check_host_available(self):
        ok, _ = check_host_available('https://api.test', session=FakeSession([FakeResponse(200)]))
        self.assertTrue(ok)
        ok, message = check_host_available(
            'https://api.test',
            session=FakeSession([requests.exceptions.ConnectionError('down')]),
        )
        self.assertFalse(ok)
        self.assertIn('недоступен', message)
        ok, _ = check_host_available(
            'https://api.test', session=FakeSession([FakeResponse(503)])
        )
        self.assertFalse(ok)
        # 401 означает, что сервер достижим
        ok, _ = check_host_available(
            'https://api.test', session=FakeSession([FakeResponse(401)])
        )
        self.assertTrue(ok)


class TTLCacheTest(unittest.TestCase):
    def test_expires(self):
        now = [0.0]
        cache = TTLCache(ttl_sec=10, clock=lambda: now[0])
        cache.set('a', 1)
        self.assertEqual(cache.get('a'), 1)
        now[0] = 9.9
        self.assertEqual(cache.get('a'), 1)
        now[0] = 10.0
        self.assertIsNone(cache.get('a'))
        cache.set('b', 2)
        cache.clear()
        self.assertIsNone(cache.get('b'))


class PowerBIClientMockTest(unittest.TestCase):
    def setUp(self):
        self.client = PowerBIClient()
        self.client.token = 'test-token'
        self.client.min_request_interval = 0
        patcher = mock.patch.object(http_retry.time, 'sleep', return_value=None)
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_make_request_success(self):
        self.client.session = FakeSession([FakeResponse(200, {'value': [1, 2]})])
        data = self.client.make_request('https://api.test/groups')
        self.assertEqual(data, {'value': [1, 2]})

    def test_make_request_403_message(self):
        self.client.session = FakeSession([FakeResponse(403, text='forbidden')])
        with self.assertRaises(APIRequestError) as ctx:
            self.client.make_request('https://api.test/groups')
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn('Доступ запрещён', str(ctx.exception))

    def test_retry_on_503(self):
        self.client.session = FakeSession([
            FakeResponse(503), FakeResponse(200, {'value': []}),
        ])
        data = self.client.make_request('https://api.test/groups')
        self.assertEqual(data, {'value': []})
        self.assertEqual(len(self.client.session.calls), 2)

    def test_workspaces_cache_and_clear(self):
        first = FakeResponse(200, {'value': [{'id': 'w1'}]})
        second = FakeResponse(200, {'value': [{'id': 'w2'}]})
        self.client.session = FakeSession([first, second])
        self.assertEqual(self.client.get_workspaces(), [{'id': 'w1'}])
        self.assertEqual(self.client.get_workspaces(), [{'id': 'w1'}])
        self.assertEqual(len(self.client.session.calls), 1)
        self.client.clear_cache()
        self.assertEqual(self.client.get_workspaces(), [{'id': 'w2'}])
        self.assertEqual(len(self.client.session.calls), 2)

    def test_datasets_cache(self):
        url_data = {'value': [{'id': 'd1', 'name': 'DS'}]}
        self.client.session = FakeSession([
            FakeResponse(200, url_data), FakeResponse(200, {'value': []}),
        ])
        self.assertEqual(len(self.client.get_datasets_in_workspace('w1')), 1)
        self.assertEqual(len(self.client.get_datasets_in_workspace('w1')), 1)
        self.assertEqual(len(self.client.session.calls), 1)
        self.assertEqual(self.client.get_datasets_in_workspace('w1', force=True), [])
        self.assertEqual(len(self.client.session.calls), 2)


class PBIRSClientMockTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http_retry.time, 'sleep', return_value=None)
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        fake_module = mock.MagicMock()
        fake_module.HttpNtlmAuth = mock.MagicMock()
        with mock.patch.dict(sys.modules, {'requests_ntlm': fake_module}):
            self.client = PowerBIReportServerClient('http://pbirs.test/Reports')
        self.client.session = FakeSession([])

    def test_make_request_success(self):
        self.client.session = FakeSession([FakeResponse(200, {'value': [{'Id': 'r1'}]})])
        data = self.client._make_request('PowerBIReports')
        self.assertEqual(data, {'value': [{'Id': 'r1'}]})
        method, url, _kwargs = self.client.session.calls[0]
        self.assertEqual(method, 'GET')
        self.assertTrue(url.endswith('/api/v2.0/PowerBIReports'))

    def test_401_message(self):
        self.client.session = FakeSession([FakeResponse(401, text='denied')])
        with self.assertRaises(PBIRSAPIError) as ctx:
            self.client._make_request('PowerBIReports')
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn('войти заново', str(ctx.exception))

    def test_extended_reports_cache(self):
        report = FakeResponse(200, {'value': []})
        self.client.session = FakeSession([report, report])
        self.assertEqual(self.client.get_extended_reports(), [])
        calls_after_first = len(self.client.session.calls)
        self.assertEqual(self.client.get_extended_reports(), [])
        self.assertEqual(len(self.client.session.calls), calls_after_first)
        self.client.clear_cache()
        self.client.get_extended_reports()
        self.assertGreater(len(self.client.session.calls), calls_after_first)


if __name__ == '__main__':
    unittest.main()
