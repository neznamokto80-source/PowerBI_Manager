"""Тесты извлечения причины ошибки и времени работы обновления."""

import unittest

from src.utils.refresh_info import (
    build_status_tooltip, extract_cloud_refresh_info, extract_cloud_refresh_details,
    extract_pbirs_refresh_details, extract_pbirs_refresh_info,
    extract_refresh_duration, extract_refresh_error,
    extract_refresh_error_details,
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
        self.assertTrue(error.startswith('Таймаут'))
        self.assertIn('Время: 10.01.2026 10:02:00', error)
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
        self.assertIn('Истек срок действия учетных данных', error)
        self.assertIn('Статус запуска: Failed', error)
        self.assertIn('Начало запуска: 10.01.2026 09:00:00', error)
        self.assertIn('Окончание запуска: 10.01.2026 09:00:15', error)
        self.assertEqual(duration, 15.0)

    def test_detailed_cloud_error_fields(self):
        payload = (
            '{"code":"ModelRefreshFailed",'
            '"message":"Произошел сбой обновления для этой модели.",'
            '"pbi.error":{"code":"DMTS_DataSourceError",'
            '"parameters":{'
            '"ErrorMessage":{"type":1,"value":"Ошибка в источнике данных: '
            'отсутствуют учетные данные."},'
            '"DataSourceName":{"type":1,"value":"SalesSource"},'
            '"ClusterUri":{"type":1,"value":"WABI-WEST-EUROPE-B-PRIMARY"},'
            '"ActivityId":{"type":1,"value":"00000000-0000-0000-0000-000000000000"},'
            '"RequestId":{"type":1,"value":' 
            '"37be85ab-2a98-4f0a-b94f-9f7fe06a6bd2"}}}}'
        )
        entry = {
            'serviceExceptionJson': payload,
            'startTime': '2026-12-31T13:42:00Z',
            'endTime': '2026-12-31T13:43:03Z',
        }
        details = extract_refresh_error_details(entry)
        self.assertIn('Произошел сбой обновления для этой модели.', details)
        self.assertIn('Код ошибки: ModelRefreshFailed', details)
        self.assertIn('Код ошибки: DMTS_DataSourceError', details)
        self.assertIn('Ошибка в источнике данных: отсутствуют учетные данные.', details)
        self.assertIn('Источник данных: SalesSource', details)
        self.assertIn('URI кластера: WABI-WEST-EUROPE-B-PRIMARY', details)
        self.assertIn('Идентификатор действия: 00000000-0000-0000-0000-000000000000', details)
        self.assertIn('Идентификатор запроса: 37be85ab-2a98-4f0a-b94f-9f7fe06a6bd2', details)
        self.assertEqual(extract_refresh_error(entry), 'ModelRefreshFailed: Произошел сбой обновления для этой модели.')
        dataset = {'last_refresh': {**entry, 'status': 'Failed'}}
        cloud_error, duration = extract_cloud_refresh_info(dataset)
        self.assertIn('Ошибка в источнике данных: отсутствуют учетные данные.', cloud_error)
        self.assertEqual(duration, 63.0)

    def test_no_error_for_successful_or_unstarted(self):
        report = {
            'Type': 'PowerBIReport',
            'ReportType': 'PowerBIReport',
            'LastStatus': 'Не запускался',
            'CacheRefreshPlans': [],
        }
        self.assertEqual(extract_pbirs_refresh_info(report), ('', None))
        self.assertEqual(extract_pbirs_refresh_details(report), '')
        self.assertEqual(
            extract_refresh_error_details({'Type': 'PowerBIReport'}), ''
        )
        cloud = {
            'last_refresh': {
                'status': 'Completed',
                'endTime': '2026-01-10T10:02:00Z',
                'requestId': 'req-1',
            },
        }
        cloud_error, cloud_duration = extract_cloud_refresh_info(cloud)
        self.assertEqual(cloud_error, '')
        self.assertIsNone(cloud_duration)

    def test_cloud_error_code_hint(self):
        entry = {
            'serviceExceptionJson':
                '{"errorCode":"ModelRefreshFailed_CredentialsNotSpecified"}',
            'startTime': '2026-12-31T14:26:26.857Z',
            'endTime': '2026-12-31T14:26:27.81Z',
            'requestId': 'req-42',
        }
        details = extract_cloud_refresh_details({'last_refresh': entry})
        self.assertIn('Не указаны учетные данные', details)
        self.assertIn(
            'Код ошибки: ModelRefreshFailed_CredentialsNotSpecified', details)
        self.assertIn('Идентификатор запроса: req-42', details)
        self.assertIn('Время: 31.12.2026 14:26:27', details)

    def test_pbirs_details_with_plan_name(self):
        report = {
            'LastStatus': 'Failed',
            'RefreshPlansList': [{
                'Id': 'p1',
                'Description': 'План продаж',
                'History': [{
                    'Status': 'Failed',
                    'ErrorMessage': '<b>Ошибка источника</b>:<br>нет доступа к базе',
                    'StartTime': '2026-01-10T09:00:00Z',
                    'EndTime': '2026-01-10T09:00:10Z',
                }],
            }],
        }
        details = extract_pbirs_refresh_details(report)
        self.assertIn('План обновления: План продаж', details)
        self.assertIn('Статус запуска: Failed', details)
        self.assertIn('Ошибка источника:', details)
        self.assertIn('нет доступа к базе', details)
        self.assertNotIn('<b>', details)

    def test_tooltip_and_result_lines(self):
        tooltip = build_status_tooltip('Failed', 'Таймаут', 75)
        self.assertIn('Статус: Failed', tooltip)
        self.assertIn('Причина: Таймаут', tooltip)
        self.assertIn('Время работы: 1 мин 15 с', tooltip)
        self.assertEqual(build_status_tooltip('Completed', '', None), 'Статус: Completed')
        multi = build_status_tooltip('Failed', 'Основная ошибка\nКод ошибки: X', None)
        self.assertIn('Причина:\n  Основная ошибка', multi)
        self.assertIn('  Код ошибки: X', multi)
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
