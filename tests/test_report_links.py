"""Тесты ссылок на отчёты и датасеты облака."""

import unittest

from src.integration.ui_integration import UIIntegration
from src.utils.report_links import (
    attach_cloud_report_links, cloud_dataset_link, cloud_dataset_url,
    cloud_object_rows, cloud_report_url, find_dataset_reports,
)


class ReportLinksTest(unittest.TestCase):
    def setUp(self):
        self.ws = 'ws-1'
        self.ds = 'ds-1'
        self.reports = [
            {
                'id': 'rep-2', 'name': 'Zeta Report', 'datasetId': self.ds,
                'webUrl': 'https://app.powerbi.com/groups/ws-1/reports/rep-2?experience=power-bi',
            },
            {
                'id': 'rep-1', 'name': 'new_hr', 'datasetId': self.ds,
                'webUrl': 'https://app.powerbi.com/groups/ws-1/reports/rep-1?experience=power-bi',
            },
            {
                'id': 'rep-3', 'name': 'Other', 'datasetId': 'ds-2',
                'webUrl': 'https://app.powerbi.com/groups/ws-1/reports/rep-3',
            },
        ]

    def test_find_dataset_reports_filters_and_sorts(self):
        found = find_dataset_reports(self.reports, self.ds)
        self.assertEqual([r['id'] for r in found], ['rep-1', 'rep-2'])
        self.assertEqual(find_dataset_reports(self.reports, 'unknown'), [])
        self.assertEqual(find_dataset_reports(None, self.ds), [])

    def test_cloud_dataset_link_prefers_report(self):
        link = cloud_dataset_link(self.ws, self.ds, self.reports)
        self.assertEqual(
            link,
            'https://app.powerbi.com/groups/ws-1/reports/rep-1?experience=power-bi',
        )
        self.assertEqual(
            cloud_dataset_link(self.ws, 'ds-2', self.reports),
            'https://app.powerbi.com/groups/ws-1/reports/rep-3',
        )
        self.assertEqual(
            cloud_dataset_link(self.ws, 'ds-noreport', self.reports),
            cloud_dataset_url(self.ws, 'ds-noreport'),
        )

    def test_report_url_without_web_url(self):
        reports = [{'id': 'rep-9', 'name': 'Only ID', 'datasetId': self.ds}]
        self.assertEqual(
            cloud_dataset_link(self.ws, self.ds, reports),
            cloud_report_url(self.ws, 'rep-9'),
        )

    def test_attach_cloud_report_links(self):
        datasets = [
            {'id': self.ds, 'name': 'new_HR(not_use)', 'workspace_id': self.ws},
            {'id': 'ds-2', 'name': 'Other DS', 'workspaceId': self.ws},
            {'id': 'ds-3', 'name': 'No Report', 'workspace_id': self.ws},
        ]
        attach_cloud_report_links(datasets, {self.ws: self.reports})
        self.assertEqual(datasets[0]['report_id'], 'rep-1')
        self.assertEqual(datasets[0]['report_name'], 'new_hr')
        self.assertIn('/reports/rep-1', datasets[0]['report_url'])
        self.assertEqual(len(datasets[0]['cloud_reports']), 2)
        self.assertIn('/reports/rep-3', datasets[1]['report_url'])
        self.assertNotIn('report_url', datasets[2])

    def test_cloud_object_rows_shows_reports_and_dataset(self):
        datasets = [
            {'id': self.ds, 'name': 'new_HR(not_use)', 'workspaceId': self.ws},
            {'id': 'ds-3', 'name': 'No Report', 'workspaceId': self.ws},
        ]
        attach_cloud_report_links(datasets, {self.ws: self.reports})
        rows = cloud_object_rows(datasets)
        self.assertEqual(
            [(r['type'], r['name']) for r in rows],
            [
                ('report', 'new_hr'),
                ('report', 'Zeta Report'),
                ('dataset', 'new_HR(not_use)'),
                ('dataset', 'No Report'),
            ],
        )
        self.assertIn('/reports/rep-1', rows[0]['url'])
        self.assertIn('/reports/rep-2', rows[1]['url'])
        self.assertEqual(
            rows[2]['url'],
            'https://app.powerbi.com/groups/ws-1/datasets/ds-1',
        )
        self.assertEqual(
            rows[3]['url'],
            'https://app.powerbi.com/groups/ws-1/datasets/ds-3',
        )
        self.assertEqual(cloud_object_rows([]), [])
        report_rows = cloud_object_rows(datasets, type_filter='report')
        self.assertEqual([r['type'] for r in report_rows], ['report', 'report'])
        dataset_rows = cloud_object_rows(datasets, type_filter='dataset')
        self.assertEqual(
            [r['name'] for r in dataset_rows],
            ['new_HR(not_use)', 'No Report'],
        )

    def test_integration_gets_report_links(self):
        reports = self.reports

        class FakeClient:
            def get_datasets_in_workspace(self, workspace_id):
                return [{'id': 'ds-1', 'name': 'new_HR(not_use)'}]

            def get_reports_in_workspace(self, workspace_id):
                return reports

            def get_last_refresh(self, workspace_id, dataset_id):
                return None

            def get_refresh_schedule(self, workspace_id, dataset_id):
                return None

        integration = UIIntegration(FakeClient(), None)
        datasets = integration.get_dataset_list(self.ws)
        self.assertEqual(len(datasets), 1)
        dataset = datasets[0]
        self.assertEqual(dataset['report_name'], 'new_hr')
        self.assertIn('/reports/rep-1', dataset['report_url'])


if __name__ == '__main__':
    unittest.main()
