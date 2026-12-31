"""Тесты общего слоя операций для облака и сервера."""

import unittest

from src.core import resource_actions as ra
from src.utils.background import CancelToken, TaskCancelled


class FakeManager:
    def __init__(self):
        self.calls = []

    def trigger_manual_refresh(self, workspace_id, dataset_id):
        self.calls.append((workspace_id, dataset_id))


class FakeClient:
    def __init__(self):
        self.plans = []
        self.downloads = []

    def execute_cache_refresh_plan(self, plan_id):
        self.plans.append(plan_id)

    def normalize_report_type(self, value):
        return value

    def download_report_content(self, report_id, report_type):
        self.downloads.append((report_id, report_type))
        return b'data'

    def export_report_pbix(self, workspace_id, report_id):
        self.downloads.append((workspace_id, report_id))
        return b'pbix'


class FakeWindow:
    def __init__(self, mode):
        self.current_mode = mode
        self.current_workspace = 'ws1'
        self.client = FakeClient()
        self.refresh_manager = FakeManager()
        self.datasets = [{'id': 'd1', 'name': 'Dataset', 'status': 'Completed'}]
        self.pbirs_reports = [{'Id': 'r1', 'Name': 'Report', 'LastStatus': 'Executing'}]


class ResourceActionsTest(unittest.TestCase):
    def test_list_and_status(self):
        cloud = FakeWindow('service')
        items = ra.list_resources(cloud)
        self.assertEqual(items[0]['id'], 'd1')
        self.assertEqual(items[0]['status'], 'Completed')
        self.assertEqual(ra.resource_status(cloud, 'd1'), 'Completed')
        self.assertEqual(ra.resource_status(cloud, 'nope'), '')

        server = FakeWindow('server')
        items = ra.list_resources(server)
        self.assertEqual(items[0]['name'], 'Report')
        self.assertEqual(ra.resource_status(server, 'r1'), 'Executing')

    def test_refresh_cloud(self):
        window = FakeWindow('service')
        results = ra.refresh_resources(window, window.datasets)
        self.assertTrue(results[0]['ok'])
        self.assertEqual(window.refresh_manager.calls, [('ws1', 'd1')])

    def test_refresh_server_without_plans(self):
        window = FakeWindow('server')
        results = ra.refresh_resources(window, window.pbirs_reports)
        self.assertFalse(results[0]['ok'])
        self.assertIn('расписаний', results[0]['error'])

    def test_refresh_server_with_plan(self):
        window = FakeWindow('server')
        report = {'Id': 'r1', 'Name': 'Report', 'RefreshPlansList': [{'Id': 'p1'}]}
        results = ra.refresh_resources(window, [report])
        self.assertTrue(results[0]['ok'])
        self.assertEqual(window.client.plans, ['p1'])

    def test_refresh_cancel(self):
        window = FakeWindow('service')
        token = CancelToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            ra.refresh_resources(window, window.datasets, token=token)

    def test_download_server(self):
        window = FakeWindow('server')
        content = ra.download_resource(window, window.pbirs_reports[0])
        self.assertEqual(content, b'data')
        self.assertEqual(window.client.downloads, [('r1', 'PowerBIReports')])

    def test_download_cloud(self):
        window = FakeWindow('service')
        content = ra.download_resource(window, {'id': 'rep1', 'workspaceId': 'ws1'})
        self.assertEqual(content, b'pbix')
        self.assertEqual(window.client.downloads, [('ws1', 'rep1')])

    def test_no_client_raises(self):
        window = FakeWindow('service')
        window.client = None
        with self.assertRaises(ConnectionError):
            ra.refresh_resources(window, window.datasets)


if __name__ == '__main__':
    unittest.main()
