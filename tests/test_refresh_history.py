"""Тесты локальной истории обновлений."""

import csv
import os
import tempfile
import unittest
import zipfile

from src.utils.refresh_history import RefreshHistory


class RefreshHistoryTest(unittest.TestCase):
    def setUp(self):
        self.history = RefreshHistory(':memory:')

    def tearDown(self):
        self.history.close()

    def test_add_and_recent(self):
        self.history.add('service', 'Dataset A', 'Completed', duration_sec=12.5,
                         finished_at='2026-01-10 10:00:00')
        self.history.add('server', 'Report B', 'Failed')
        self.assertEqual(self.history.count(), 2)
        rows = self.history.recent()
        self.assertEqual(rows[0]['name'], 'Report B')
        self.assertEqual(rows[0]['status'], 'Failed')
        self.assertEqual(rows[1]['mode'], 'service')
        self.assertEqual(rows[1]['duration_sec'], 12.5)
        self.assertEqual(rows[1]['error_reason'], '')

    def test_error_reason_saved_and_exported(self):
        self.history.add('service', 'Dataset A', 'Failed', duration_sec=4.0,
                         error_reason='Таймаут источника')
        rows = self.history.recent()
        self.assertEqual(rows[0]['error_reason'], 'Таймаут источника')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'history.csv')
            self.history.export_csv(path)
            with open(path, 'r', encoding='utf-8-sig', newline='') as handle:
                csv_rows = list(csv.reader(handle, delimiter=';'))
        self.assertEqual(csv_rows[0][5], 'Причина')
        self.assertEqual(csv_rows[1][5], 'Таймаут источника')

    def test_query_filters(self):
        self.history.add('service', 'Sales Daily', 'Completed',
                         finished_at='2026-01-10 10:00:00')
        self.history.add('service', 'Sales Hourly', 'Failed',
                         finished_at='2026-01-15 10:00:00')
        self.history.add('server', 'Finance Report', 'Failed',
                         finished_at='2026-02-01 10:00:00')
        self.assertEqual(len(self.history.query(name='sales')), 2)
        self.assertEqual(len(self.history.query(status='Failed')), 2)
        self.assertEqual(len(self.history.query(name='sales', status='Completed')), 1)
        by_date = self.history.query(date_from='2026-01-12', date_to='2026-01-31')
        self.assertEqual([r['name'] for r in by_date], ['Sales Hourly'])
        self.assertEqual(len(self.history.query(date_from='2026-01-15', date_to='2026-01-15')), 1)

    def test_delete_older_than_and_clear(self):
        self.history.add('service', 'Old', 'Completed', finished_at='2020-01-01 10:00:00')
        self.history.add('service', 'New', 'Completed')
        removed = self.history.delete_older_than(30)
        self.assertEqual(removed, 1)
        self.assertEqual(self.history.count(), 1)
        self.assertEqual(self.history.clear(), 1)
        self.assertEqual(self.history.count(), 0)

    def test_export_csv(self):
        self.history.add('service', 'Dataset A', 'Completed', duration_sec=3.0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'history.csv')
            count = self.history.export_csv(path)
            self.assertEqual(count, 1)
            with open(path, 'r', encoding='utf-8-sig', newline='') as handle:
                rows = list(csv.reader(handle, delimiter=';'))
        self.assertEqual(rows[0][0], 'Завершено')
        self.assertEqual(rows[1][2], 'Dataset A')
        self.assertEqual(rows[1][4], '3.0')

    def test_export_xlsx(self):
        self.history.add('service', 'Dataset A', 'Completed', duration_sec=3.0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'history.xlsx')
            count = self.history.export_xlsx(path)
            self.assertEqual(count, 1)
            with zipfile.ZipFile(path) as archive:
                sheet = archive.read('xl/worksheets/sheet1.xml').decode('utf-8')
        self.assertIn('Dataset A', sheet)
        self.assertIn('Завершено', sheet)


if __name__ == '__main__':
    unittest.main()
