"""Тесты извлечения причины ошибки и времени работы обновления."""

import unittest

from src.utils.refresh_info import (
    build_status_tooltip, extract_cloud_refresh_info, extract_pbirs_refresh_info,
    extract_refresh_duration, extract_refresh_error,
)
from src.ui.widgets.refresh_result_dialog import format_result_lines


class RefreshInfoTest(unittest.TestCase):
    def test_cloud_error_json(self):
        entry = {
            'serviceExceptionJson': (
                '{"code":"DatasetRefreshFailed",'
                '"message":"Не удалось подключиться к источнику"}'
            ),
            'startTime': '2026-01-10T10:00:00Z',
            'endTime': '2026-01-10T10:00:42Z',
        }
        self.assertEqual(
            extract_refresh_error(entry),
            'DatasetRefreshFailed: Не удалось подключиться к источнику',
        )
        self.assertEqual(extract_refresh_duration(entry), 42.0)

    def test_plain_error_and_details(self):
        entry = {'error': 'Нарушен пароль учетной записи'}
        self.assertEqual(
            extract_refresh_error(entry), 'Нарушен пароль учетной записи'
        )
        details = {'details': [{'message': 'Ошибка 1'}, {'message': 'Ошибка 2'}]}
        self.assertEqual(extract_refresh_error(details), 'Ошибка 1; Ошибка 2')
        self.assertEqual(extract_refresh_error({}), '')
        self.assertEqual(extract_refresh_error(None), '')

    def test_duration_keys(self):
        self.assertEqual(extract_refresh_duration({'durationSeconds': 12}), 12.0)
        self.assertEqual(extract_refresh_duration({'LastDurationSec': 5.5}), 5.5)
        self.assertIsNone(extract_refresh_duration({'status': 'Failed'}))

    def test_cloud_dataset_info(self):
        dataset = {
            'id': 'd1',
            'last_refresh': {
                'status': 'Failed',
                'serviceExceptionJson': '{"message":"Таймаут"}',
                'startTime': '2026-01-10T10:00:00Z',
                'endTime': '2026-01-10T10:02:00Z',
            },
        }
        error, duration = extract_cloud_refresh_info(dataset)
        self.assertEqual(error, 'Таймаут')
        self.assertEqual(duration, 120.0)
        self.assertEqual(extract_cloud_refresh_info({}), ('', None))

    def test_pbirs_info_from_plan_history(self):
        report = {
            'LastStatus': 'Failed',
            'RefreshPlansList': [{
                'Id': 'p1',
                'History': [
                    {
                        'Status': 'Completed',
                        'StartTime': '2026-01-09T09:00:00Z',
                        'EndTime': '2026-01-09T09:00:30Z',
                    },
                    {
                        'Status': 'Failed',
                        'ErrorMessage': 'Истек срок действия учетных данных',
                        'StartTime': '2026-01-10T09:00:00Z',
                        'EndTime': '2026-01-10T09:00:15Z',
                    },
                ],
            }],
        }
        error, duration = extract_pbirs_refresh_info(report)
        self.assertEqual(error, 'Истек срок действия учетных данных')
        self.assertEqual(duration, 15.0)

    def test_tooltip_and_result_lines(self):
        tooltip = build_status_tooltip('Failed', 'Таймаут', 75)
        self.assertIn('Статус: Failed', tooltip)
        self.assertIn('Причина: Таймаут', tooltip)
        self.assertIn('Время работы: 1 мин 15 с', tooltip)
        self.assertEqual(build_status_tooltip('Completed', '', None), 'Статус: Completed')
        lines = format_result_lines([
            {'name': 'A', 'status': 'Failed', 'error': 'Таймаут', 'duration_sec': 65},
            ('B', 'Completed'),
        ])
        self.assertIn('• A: Failed', lines)
        self.assertIn('Причина: Таймаут', lines)
        self.assertIn('Время работы: 1 мин 5 с', lines)
        self.assertIn('• B: Completed', lines)


if __name__ == '__main__':
    unittest.main()
