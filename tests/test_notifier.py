"""Тесты текстов уведомлений (Email и мессенджеры)."""

import unittest

from src.utils.notifier import (
    build_daily_summary, build_error_notification, collect_failed_details,
    collect_status_details,
)


class _FakeApp:
    def __init__(self, mode, datasets=None, reports=None):
        self.current_mode = mode
        self.datasets = datasets or []
        self.pbirs_reports = reports or []


class NotifierTest(unittest.TestCase):
    def setUp(self):
        self.datasets = [
            {
                'id': 'd1', 'name': 'Sales Daily', 'status': 'Failed',
                'last_refresh': {
                    'status': 'Failed',
                    'startTime': '2026-12-31T09:00:00Z',
                    'endTime': '2026-12-31T09:02:05Z',
                    'serviceExceptionJson': (
                        '{"code":"ModelRefreshFailed",'
                        '"message":"Таймаут источника <Sales>"}'
                    ),
                },
            },
            {
                'id': 'd2', 'name': 'Finance', 'status': 'Completed',
                'last_refresh': {
                    'status': 'Completed',
                    'startTime': '2026-12-31T08:00:00Z',
                    'endTime': '2026-12-31T08:00:30Z',
                },
            },
        ]

    def test_summary_contains_failure_details(self):
        text = build_daily_summary(_FakeApp('service', datasets=self.datasets))
        self.assertIn('Сбои обновления (1):', text)
        self.assertIn('• Sales Daily — Failed', text)
        self.assertIn('Причина: Таймаут источника <Sales>', text)
        self.assertIn('Код ошибки: ModelRefreshFailed', text)
        self.assertIn('Последнее обновление: 31.12.2026 09:02', text)
        self.assertIn('Время работы: 2 мин 5 с', text)
        self.assertNotIn('• Finance —', text)

    def test_summary_all_statuses_option(self):
        text = build_daily_summary(
            _FakeApp('service', datasets=self.datasets),
            include_all_statuses=True,
        )
        self.assertIn('Статусы обновления (2):', text)
        self.assertIn('• Sales Daily — Failed', text)
        self.assertIn('• Finance — Completed', text)
        self.assertIn('время: 30 с', text)

    def test_summary_no_errors(self):
        app = _FakeApp('service', datasets=[self.datasets[1]])
        text = build_daily_summary(app)
        self.assertIn('Ошибок последнего обновления нет.', text)
        self.assertNotIn('Сбои обновления', text)

    def test_error_notification_html_escapes(self):
        app = _FakeApp('service', datasets=self.datasets)
        plain = build_error_notification(self.datasets, 'service', html_mode=False)
        html = build_error_notification(self.datasets, 'service', html_mode=True)
        self.assertIn('⚠ Новые ошибки обновления:', plain)
        self.assertIn('Причина: Таймаут источника <Sales>', plain)
        self.assertIn('Код ошибки: ModelRefreshFailed', plain)
        self.assertIn('Время работы: 2 мин 5 с', plain)
        self.assertIn('&lt;Sales&gt;', html)
        self.assertIn('<b>Sales Daily</b>', html)
        self.assertEqual(build_error_notification([], 'service'), '')

    def test_pbirs_failure_details(self):
        reports = [{
            'Id': 'r1', 'Name': 'Finance Report', 'LastStatus': 'Failed',
            'LastRunDisplayFull': '31.12.2026 в 09:15',
            'RefreshPlansList': [{
                'Id': 'p1',
                'History': [{
                    'Status': 'Failed',
                    'ErrorMessage': 'Истек срок действия учетных данных',
                    'StartTime': '2026-12-31T09:14:00Z',
                    'EndTime': '2026-12-31T09:15:00Z',
                }],
            }],
        }]
        app = _FakeApp('server', reports=reports)
        text = build_daily_summary(app)
        self.assertIn('• Finance Report — Failed', text)
        self.assertIn('Причина: Истек срок действия учетных данных', text)
        self.assertIn('Последнее обновление: 31.12.2026 в 09:15', text)
        self.assertIn('Время работы: 1 мин', text)
        details = collect_failed_details(reports, 'server')
        self.assertEqual(details[0]['duration_sec'], 60.0)
        statuses = collect_status_details(reports, 'server')
        self.assertEqual(statuses[0]['status'], 'Failed')
        notification = build_error_notification(reports, 'server')
        self.assertIn('• Finance Report — Failed', notification)
        self.assertIn('Причина: Истек срок действия учетных данных', notification)
        self.assertIn('Время работы: 1 мин', notification)


if __name__ == '__main__':
    unittest.main()
