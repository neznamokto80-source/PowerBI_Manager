"""Тесты операций с папками PBIRS на моках REST API."""

import sys
import unittest
from unittest import mock

from src.core.powerbi_report_server_client import (
    APIRequestError,
    PowerBIReportServerClient,
)
from src.utils import http_retry
from src.utils.http_retry import friendly_http_error
from src.utils.pbirs_folders import extract_folder_paths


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


class PBIRSFoldersTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http_retry.time, 'sleep', return_value=None)
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        fake_module = mock.MagicMock()
        fake_module.HttpNtlmAuth = mock.MagicMock()
        with mock.patch.dict(sys.modules, {'requests_ntlm': fake_module}):
            self.client = PowerBIReportServerClient('http://pbirs.test/Reports')
        self.client.session = FakeSession([])

    def test_create_folder_root_201(self):
        created = {'Id': 'f-1', 'Name': 'Отчёты', 'Path': '/Отчёты'}
        self.client.session = FakeSession([FakeResponse(201, created)])
        result = self.client.create_folder('Отчёты', '/')
        self.assertEqual(result['Id'], 'f-1')
        method, url, kwargs = self.client.session.calls[0]
        self.assertEqual(method, 'POST')
        self.assertEqual(url, 'http://pbirs.test/Reports/api/v2.0/Folders')
        self.assertEqual(kwargs['json'], {
            '@odata.type': '#Model.Folder',
            'Path': '/',
            'Name': 'Отчёты',
        })

    def test_create_folder_nested_normalizes_parent(self):
        self.client.session = FakeSession([FakeResponse(201, {'Id': 'f-2'})])
        self.client.create_folder('Отчёт 2026', '/Продажи/')
        _method, _url, kwargs = self.client.session.calls[0]
        self.assertEqual(kwargs['json']['Path'], '/Продажи')
        self.assertEqual(kwargs['json']['Name'], 'Отчёт 2026')

    def test_create_folder_201_empty_body(self):
        self.client.session = FakeSession([FakeResponse(201, payload=None, text='')])
        self.assertEqual(self.client.create_folder('Пустая'), {})

    def test_create_folder_conflict_409(self):
        self.client.session = FakeSession([FakeResponse(409, text='Conflict')])
        with self.assertRaises(APIRequestError) as ctx:
            self.client.create_folder('Продажи', '/')
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn('уже существует', str(ctx.exception))
        self.assertIn('/Продажи', str(ctx.exception))

    def test_catalog_item_endpoint_encodes_path(self):
        endpoint = self.client.catalog_item_endpoint("/Отдел продаж/O'Brien #1")
        self.assertTrue(endpoint.startswith("CatalogItems(Path='/"))
        self.assertNotIn(' ', endpoint)
        self.assertNotIn('#', endpoint)
        self.assertIn('%20', endpoint)
        self.assertIn('%23', endpoint)
        self.assertIn("O''Brien", endpoint)
        self.assertNotIn('Отдел', endpoint)

    def test_catalog_item_endpoint_normalizes(self):
        self.assertEqual(
            self.client.catalog_item_endpoint(''),
            "CatalogItems(Path='/')",
        )
        self.assertEqual(
            self.client.catalog_item_endpoint('A\\B/'),
            "CatalogItems(Path='/A/B')",
        )

    def test_get_catalog_item_encodes_request_url(self):
        self.client.session = FakeSession([FakeResponse(200, {'Id': 'f-3'})])
        item = self.client.get_catalog_item('/Отдел продаж')
        self.assertEqual(item['Id'], 'f-3')
        method, url, _kwargs = self.client.session.calls[0]
        self.assertEqual(method, 'GET')
        self.assertTrue(url.endswith(
            "/api/v2.0/CatalogItems(Path='/%D0%9E%D1%82%D0%B4%D0%B5%D0%BB%20"
            "%D0%BF%D1%80%D0%BE%D0%B4%D0%B0%D0%B6')"
        ))

    def test_get_catalog_item_404(self):
        self.client.session = FakeSession([FakeResponse(404, text='Not found')])
        with self.assertRaises(APIRequestError) as ctx:
            self.client.get_catalog_item('/Нет такой')
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertIn('не найдена', str(ctx.exception))

    def test_rename_folder_patch(self):
        self.client.session = FakeSession([
            FakeResponse(200, {
                'Id': 'f-15', 'Name': 'Старая', 'Path': '/Архив/Старая',
                'Description': 'Описание',
            }),
            FakeResponse(204, payload=None, text=''),
        ])
        self.client.rename_folder('/Архив/Старая', 'Новая')
        self.assertEqual(len(self.client.session.calls), 2)
        get_method, get_url, _ = self.client.session.calls[0]
        self.assertEqual(get_method, 'GET')
        self.assertIn('CatalogItems(Path=', get_url)
        patch_method, patch_url, patch_kwargs = self.client.session.calls[1]
        self.assertEqual(patch_method, 'PATCH')
        self.assertEqual(patch_url, 'http://pbirs.test/Reports/api/v2.0/Folders(f-15)')
        self.assertEqual(patch_kwargs['json'], {
            '@odata.type': '#Model.Folder',
            'Id': 'f-15',
            'Name': 'Новая',
            'Path': '/Архив/Новая',
            'Description': 'Описание',
            'Type': 'Folder',
        })

    def test_rename_folder_conflict_409(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'Id': 'f-15'}),
            FakeResponse(409, text='Conflict'),
        ])
        with self.assertRaises(APIRequestError) as ctx:
            self.client.rename_folder('/Старая', 'Занятая')
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn('уже существует', str(ctx.exception))

    def test_rename_folder_missing_id(self):
        self.client.session = FakeSession([FakeResponse(200, {})])
        with self.assertRaises(APIRequestError) as ctx:
            self.client.rename_folder('/Нет', 'Новая')
        self.assertEqual(ctx.exception.status_code, 404)

    def test_delete_folder_delete(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'Id': 'f-77'}),
            FakeResponse(200, payload=None, text=''),
        ])
        self.client.delete_folder('/Удалить')
        self.assertEqual(len(self.client.session.calls), 2)
        method, url, _kwargs = self.client.session.calls[1]
        self.assertEqual(method, 'DELETE')
        self.assertEqual(url, 'http://pbirs.test/Reports/api/v2.0/Folders(f-77)')

    def test_delete_folder_204(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'Id': 'f-78'}),
            FakeResponse(204, payload=None, text=''),
        ])
        self.client.delete_folder('/Удалить')
        self.assertEqual(self.client.session.calls[1][0], 'DELETE')

    def test_ensure_folder_path_creates_missing_nested(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'value': [
                {'Name': 'folder1', 'Path': '/folder1', 'Type': 'Folder'},
            ]}),
            FakeResponse(201, {'Id': 'f-12', 'Path': '/folder1/folder12'}),
            FakeResponse(201, {'Id': 'f-123', 'Path': '/folder1/folder12/12'}),
        ])
        result = self.client.ensure_folder_path('folder1/folder12/12/')
        self.assertEqual(result, '/folder1/folder12/12')
        posts = [c for c in self.client.session.calls if c[0] == 'POST']
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0][2]['json']['Name'], 'folder12')
        self.assertEqual(posts[0][2]['json']['Path'], '/folder1')
        self.assertEqual(posts[1][2]['json']['Name'], '12')
        self.assertEqual(posts[1][2]['json']['Path'], '/folder1/folder12')

    def test_ensure_folder_path_ignores_conflict_409(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'value': []}),
            FakeResponse(409, text='Conflict'),
        ])
        self.assertEqual(self.client.ensure_folder_path('/A'), '/A')

    def test_ensure_folder_path_root_does_nothing(self):
        self.client.session = FakeSession([])
        self.assertEqual(self.client.ensure_folder_path('/'), '/')
        self.assertEqual(self.client.session.calls, [])

    def test_update_report_patch_payload(self):
        self.client.session = FakeSession([
            FakeResponse(200, {'Id': 'rep 1'}),
        ])
        self.client.update_report('rep 1', 'Новое имя', '/Новая папка/')
        method, url, kwargs = self.client.session.calls[0]
        self.assertEqual(method, 'PATCH')
        self.assertTrue(url.endswith('/api/v2.0/PowerBIReports(rep%201)'))
        self.assertEqual(kwargs['json'], {
            '@odata.type': '#Model.PowerBIReport',
            'Id': 'rep 1',
            'Name': 'Новое имя',
            'Path': '/Новая папка/Новое имя',
        })

    def test_get_folders_parses_collection(self):
        self.client.session = FakeSession([FakeResponse(200, {'value': [
            {'Id': 'f-1', 'Name': 'Продажи', 'Path': '/Продажи', 'Type': 'Folder'},
            {'Id': 'f-2', 'Name': '2026', 'Path': '/Продажи/2026', 'Type': 'Folder'},
        ]})])
        folders = self.client.get_folders()
        self.assertEqual(len(folders), 2)
        method, url, _kwargs = self.client.session.calls[0]
        self.assertEqual(method, 'GET')
        self.assertEqual(url, 'http://pbirs.test/Reports/api/v2.0/Folders')

    def test_get_folders_plain_list_and_empty(self):
        self.client.session = FakeSession([
            FakeResponse(200, [{'Name': 'А'}, {'Name': 'Б'}]),
            FakeResponse(200, {'value': []}),
        ])
        self.assertEqual(len(self.client.get_folders()), 2)
        self.assertEqual(self.client.get_folders(), [])

    def test_extract_folder_paths_includes_empty_server_folders(self):
        server_folders = [
            {'Name': 'Пустая', 'Path': '/Пустая', 'Type': 'Folder'},
            {'Name': 'Вложенная', 'Path': '/Архив/Вложенная', 'Type': 'Folder'},
            {'Name': 'Отчёт', 'Path': '/Продажи/Отчёт', 'Type': 'PowerBIReport'},
        ]
        reports = [
            {'Name': 'Отчёт', 'Path': '/Продажи/Отчёт'},
        ]
        paths = extract_folder_paths(server_folders, reports)
        self.assertEqual(paths, ['/', '/Архив', '/Архив/Вложенная', '/Продажи', '/Пустая'])

    def test_extract_folder_paths_without_server_folders(self):
        reports = [
            {'Path': '/A/B/Report'},
            {'Path': '/Корневой отчёт'},
            {'Path': '/A/Report 2'},
        ]
        paths = extract_folder_paths([], reports)
        self.assertEqual(paths, ['/', '/A', '/A/B'])

    def test_friendly_error_409(self):
        self.assertIn('уже существует', friendly_http_error(409, 'already'))
        self.assertIn('не найден', friendly_http_error(404))


if __name__ == '__main__':
    unittest.main()
