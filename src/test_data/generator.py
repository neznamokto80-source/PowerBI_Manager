#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор тестовых данных для демонстрации, скриншотов и проверок.

Данные двух типов:
- облако Power BI: рабочие области, датасеты, отчёты, история обновлений,
  ошибки обновления, расписания;
- сервер PBIRS: отчёты в иерархии папок «Весь каталог / Личные рабочие области /
  Папка 1…10» с планами обновления, историей и ошибками.

Запуск из командной строки:
    python -m src.test_data.generator [файл.json]
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from src.utils.report_links import attach_cloud_report_links

DEMO_WORKSPACE_ID = 'demo-workspace-001'
DEMO_WORKSPACE_NAME = 'Аналитика продаж'
DEMO_WORKSPACE_ID_2 = 'demo-workspace-002'
DEMO_WORKSPACE_NAME_2 = 'Личные рабочие области'


def _iso(dt: datetime) -> str:
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _display(dt: datetime) -> str:
    return dt.strftime('%d.%m.%Y %H:%M')


def _error_json(code: str, message: str, *, datasource: str = 'SalesDB',
                activity_id: str = 'a1b2c3d4-e5f6-4a7b-8c9d-000000000001',
                request_id: str = 'req-0001',
                error_code: str = 'DMTS_DataSourceError') -> str:
    payload = {
        'code': code,
        'message': message,
        'pbi.error': {
            'code': error_code,
            'parameters': {
                'ErrorMessage': {'type': 1, 'value': message},
                'DataSourceName': {'type': 1, 'value': datasource},
                'ClusterUri': {
                    'type': 1,
                    'value': 'https://wabi-west-europe-api.analysis.windows.net/',
                },
                'ActivityId': {'type': 1, 'value': activity_id},
                'RequestId': {'type': 1, 'value': request_id},
            },
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _history_entry(when: datetime, duration_min: int, status: str,
                   refresh_type: str = 'Scheduled', error: Optional[str] = None,
                   request_id: str = 'req-history') -> Dict[str, Any]:
    start = when
    end = when + timedelta(minutes=duration_min) if status != 'In progress' else None
    entry = {
        'requestId': request_id,
        'refreshType': refresh_type,
        'startTime': _iso(start),
        'status': status,
    }
    if end is not None:
        entry['endTime'] = _iso(end)
    if error:
        entry['serviceExceptionJson'] = error
    return entry


def generate_demo_datasets(workspace_id: str = DEMO_WORKSPACE_ID,
                           workspace_name: str = DEMO_WORKSPACE_NAME,
                           now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Возвращает список демо-датасетов облака Power BI с отчётами и историей."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)

    specs = [
        {
            'id': 'ds-sales-001', 'name': 'Аналитика продаж',
            'status': 'Completed', 'schedule': True,
            'last': now - timedelta(hours=3), 'duration': 6,
            'reports': ['Аналитика продаж'],
            'error': None,
        },
        {
            'id': 'ds-margin-002', 'name': 'Продажи и маржа',
            'status': 'Failed', 'schedule': True,
            'last': now - timedelta(hours=5), 'duration': 2,
            'reports': ['Продажи и маржа', 'Дашборд директора'],
            'error': _error_json(
                'ModelRefreshFailed_CredentialsNotSpecified',
                'Учётные данные для источника данных не заданы. '
                'Обновите учётные данные в параметрах датасета.',
                datasource='SalesDB', request_id='req-margin-002',
                activity_id='5f0e2c11-1111-4aaa-9bbb-000000000002',
            ),
        },
        {
            'id': 'ds-finance-003', 'name': 'Финансы',
            'status': 'Completed', 'schedule': True,
            'last': now - timedelta(hours=8), 'duration': 11,
            'reports': ['Финансовый отчёт'],
            'error': None,
        },
        {
            'id': 'ds-hr-004', 'name': 'Кадры (not_use)',
            'status': 'Failed', 'schedule': False,
            'last': now - timedelta(days=1), 'duration': 3,
            'reports': ['HR'],
            'error': _error_json(
                'ModelRefreshFailed_Timeout',
                'Истекло время ожидания ответа от сервера базы данных '
                '(30 минут).',
                datasource='HR_DB', request_id='req-hr-004',
                error_code='DMTS_QueryTimeout',
            ),
        },
        {
            'id': 'ds-marketing-005', 'name': 'Маркетинг',
            'status': 'In progress', 'schedule': True,
            'last': now - timedelta(minutes=12), 'duration': 0,
            'reports': ['Маркетинговые кампании'],
            'error': None,
        },
        {
            'id': 'ds-logistics-006', 'name': 'Логистика',
            'status': 'Completed', 'schedule': None,
            'last': now - timedelta(days=2), 'duration': 5,
            'reports': ['Логистика поставок'],
            'error': None,
        },
        {
            'id': 'ds-budget-007', 'name': 'Бюджет 2026',
            'status': 'Completed', 'schedule': True,
            'last': now - timedelta(hours=1), 'duration': 4,
            'reports': ['Бюджет 2026'],
            'error': None,
        },
        {
            'id': 'ds-forecast-008', 'name': 'Прогноз спроса',
            'status': 'Failed', 'schedule': True,
            'last': now - timedelta(hours=2), 'duration': 7,
            'reports': ['Прогноз спроса'],
            'error': _error_json(
                'ModelRefreshFailed_DataSourceError',
                'Не удалось подключиться к источнику данных ForecastDW: '
                'сервер не найден или недоступен.',
                datasource='ForecastDW', request_id='req-forecast-008',
                activity_id='9a8b7c6d-2222-4ccc-8ddd-000000000008',
            ),
        },
    ]

    datasets: List[Dict[str, Any]] = []
    reports_by_ws: Dict[str, List[Dict[str, Any]]] = {workspace_id: []}

    for idx, spec in enumerate(specs, start=1):
        last = spec['last']
        status = spec['status']
        schedule_enabled = spec['schedule']
        if schedule_enabled is True:
            refresh_schedule = {
                'enabled': True,
                'days': ['Monday', 'Tuesday', 'Wednesday', 'Thursday',
                         'Friday', 'Saturday', 'Sunday'],
                'times': ['06:00', '18:00'],
                'localTimeZoneId': 'UTC+06:00',
            }
        elif schedule_enabled is False:
            refresh_schedule = {'enabled': False, 'days': [], 'times': []}
        else:
            refresh_schedule = {}

        last_refresh: Dict[str, Any] = {
            'requestId': f'req-{spec["id"]}',
            'refreshType': 'Scheduled',
            'startTime': _iso(last),
            'status': status,
        }
        if status != 'In progress':
            end = last + timedelta(minutes=spec['duration'])
            last_refresh['endTime'] = _iso(end)
            last_refresh['durationSeconds'] = spec['duration'] * 60
        if spec['error']:
            last_refresh['serviceExceptionJson'] = spec['error']

        history = []
        for back in range(4, 0, -1):
            when = last - timedelta(days=back)
            if back == 1:
                history.append(_history_entry(
                    when, spec['duration'], status,
                    error=spec['error'],
                    request_id=f'hist-{spec["id"]}-{back}',
                ))
            else:
                history.append(_history_entry(
                    when, spec['duration'] + 1, 'Completed',
                    request_id=f'hist-{spec["id"]}-{back}',
                ))
        history.reverse()

        ds = {
            'id': spec['id'],
            'name': spec['name'],
            'status': status,
            'workspaceId': workspace_id,
            'workspace_id': workspace_id,
            'workspace': workspace_name,
            'workspace_name': workspace_name,
            'lastRefreshTime': _display(last),
            'nextRefreshTime': '',
            'refresh_schedule': refresh_schedule,
            'isRefreshable': True,
            'configuredBy': 'olga.petrova@example.com',
            'last_refresh': last_refresh,
            'history': history,
            'demo': True,  # тестовые данные: реальные запросы к API не нужны
            'has_errors': status == 'Failed',
            'size_mb': 120 + idx * 35,
        }
        datasets.append(ds)

        for report_name in spec['reports']:
            report_id = f'rep-{spec["id"]}-{len(reports_by_ws[workspace_id]) + 1}'
            reports_by_ws[workspace_id].append({
                'id': report_id,
                'name': report_name,
                'datasetId': spec['id'],
                'workspaceId': workspace_id,
                'reportType': 'PowerBIReport',
                'webUrl': (
                    'https://app.powerbi.com/groups/'
                    f'{workspace_id}/reports/{report_id}'
                ),
            })

    attach_cloud_report_links(datasets, reports_by_ws)
    return datasets


def generate_demo_workspaces() -> List[Dict[str, Any]]:
    """Рабочие области облака для демо-режима."""
    return [
        {'id': DEMO_WORKSPACE_ID, 'name': DEMO_WORKSPACE_NAME, 'type': 'Workspace'},
        {'id': DEMO_WORKSPACE_ID_2, 'name': DEMO_WORKSPACE_NAME_2, 'type': 'Workspace'},
    ]


# ---------- PBIRS ----------

PBIRS_ROOT = '/Весь каталог'
PBIRS_PERSONAL = PBIRS_ROOT + '/Личные рабочие области'


def _pbirs_report(report_id: str, name: str, folder: str, *,
                  report_type: str = 'PowerBIReport',
                  failed: bool = False,
                  no_schedule: bool = False,
                  now: datetime,
                  last_hours_ago: int = 3,
                  error_message: str = '') -> Dict[str, Any]:
    path = f'{folder}/{name}'
    last_run = now - timedelta(hours=last_hours_ago)
    start = last_run - timedelta(minutes=5)

    if no_schedule:
        plans: List[Dict[str, Any]] = []
        history: List[Dict[str, Any]] = []
    else:
        schedule = {
            'ScheduleID': f'sched-{report_id}',
            'Definition': {
                'StartDateTime': _iso(now - timedelta(days=30)),
                'EndDate': _iso(now + timedelta(days=365)),
                'Recurrence': {
                    'WeeklyRecurrence': {
                        'WeeksInterval': 1,
                        'DaysOfWeek': {
                            'Monday': True, 'Tuesday': True, 'Wednesday': True,
                            'Thursday': True, 'Friday': True, 'Saturday': False,
                            'Sunday': False,
                        },
                    }
                },
            },
        }
        history = []
        for back in (3, 2, 1):
            hist_start = start - timedelta(days=back)
            hist_end = hist_start + timedelta(minutes=4)
            history.append({
                'Status': 'Completed',
                'StartTime': _iso(hist_start),
                'EndTime': _iso(hist_end),
                'ErrorMessage': None,
                'ProcessType': 'RefreshCache',
            })
        if failed:
            history.append({
                'Status': 'Failed',
                'StartTime': _iso(start),
                'EndTime': _iso(last_run),
                'ErrorMessage': error_message or (
                    'Не удалось обновить кэш отчёта: '
                    'ошибка подключения к источнику данных.'
                ),
                'ProcessType': 'RefreshCache',
            })
        else:
            history.append({
                'Status': 'Completed',
                'StartTime': _iso(start),
                'EndTime': _iso(last_run),
                'ErrorMessage': None,
                'ProcessType': 'RefreshCache',
            })
        history.reverse()  # новые записи первыми
        plans = [{
            'Id': f'plan-{report_id}',
            'Name': f'План обновления — {name}',
            'Description': 'Ежедневное обновление кэша',
            'LastRunTime': _iso(last_run),
            'LastStatus': 'Failed' if failed else 'Completed',
            'Schedule': schedule,
            'History': history,
        }]

    data_sources = [{
        'Name': 'SalesDB',
        'ConnectionString': 'Data Source=sql-sales.example.local;Initial Catalog=Sales;',
        'DataModelDataSource': {
            'Kind': 'SQL',
            'Username': 'EXAMPLE\\svc_pbi',
            'AuthType': 'UsernamePassword',
        },
    }]

    return {
        'Id': report_id,
        'Name': name,
        'Path': path,
        'Description': f'Демонстрационный отчёт «{name}» для тестовых данных.',
        'Type': report_type,
        'ReportType': report_type,
        'ReportTypeDisplay': 'Power BI' if report_type == 'PowerBIReport' else 'Paginated',
        'CreatedBy': 'EXAMPLE\\olga.petrova',
        'CreatedDate': _iso(now - timedelta(days=90)),
        'ModifiedBy': 'EXAMPLE\\ivan.sidorov',
        'ModifiedDate': _iso(now - timedelta(days=2)),
        'Size': 1_250_000 + last_hours_ago * 100_000,
        'DataSources': data_sources,
        'CacheRefreshPlans': plans,
    }


def generate_demo_pbirs_reports(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Возвращает демо-отчёты PBIRS в иерархии папок как на скриншоте."""
    now = now or datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)

    specs = [
        # (id, имя отчёта, папка, тип, сбой, без расписания, часов назад, текст ошибки)
        ('pbirs-01', 'Личный отчёт', PBIRS_PERSONAL + '/Личная рабочая область Сотрудника',
         'PowerBIReport', False, False, 2, ''),
        ('pbirs-02', 'Отчёт по продажам', PBIRS_PERSONAL + '/Папка 1',
         'PowerBIReport', False, False, 4, ''),
        ('pbirs-03', 'Отчёт Папка 8', PBIRS_PERSONAL + '/Папка 2/Папка 8',
         'PowerBIReport', True, False, 3, 'Не удалось подключиться к источнику SalesDB.'),
        ('pbirs-04', 'Отчёт Папка 10', PBIRS_PERSONAL + '/Папка 3/Папка 10',
         'PowerBIReport', False, False, 5, ''),
        ('pbirs-05', 'Отчёт Папка 9', PBIRS_PERSONAL + '/Папка 3/Папка 9',
         'PaginatedReport', True, False, 6, 'Ошибка учётных данных источника SalesDB.'),
        ('pbirs-06', 'Отчёт Папка 4', PBIRS_PERSONAL + '/Папка 4',
         'PowerBIReport', False, True, 20, ''),
        ('pbirs-07', 'Отчёт Папка 5', PBIRS_PERSONAL + '/Папка 5',
         'PaginatedReport', False, False, 7, ''),
        ('pbirs-08', 'Отчёт Папка 6', PBIRS_PERSONAL + '/Папка 6',
         'PowerBIReport', False, False, 8, ''),
        ('pbirs-09', 'Отчёт Папка 7', PBIRS_PERSONAL + '/Папка 7',
         'PowerBIReport', False, True, 24, ''),
    ]
    reports: List[Dict[str, Any]] = []
    for rid, name, folder, rtype, failed, no_schedule, ago, err in specs:
        reports.append(_pbirs_report(
            rid, name, folder,
            report_type=rtype, failed=failed, no_schedule=no_schedule,
            now=now, last_hours_ago=ago, error_message=err,
        ))
    return reports


def generate_test_data() -> Dict[str, Any]:
    """Полный набор тестовых данных: облако и PBIRS."""
    return {
        'generated_at': _iso(datetime.now(timezone.utc).replace(microsecond=0,
                                                              tzinfo=None)),
        'workspaces': generate_demo_workspaces(),
        'datasets': generate_demo_datasets(),
        'pbirs_reports': generate_demo_pbirs_reports(),
    }


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    data = generate_test_data()
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if argv:
        out_path = argv[0]
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(text)
        print(f'Тестовые данные сохранены: {out_path}')
        print(f'Датасетов: {len(data["datasets"])}, '
              f'отчётов PBIRS: {len(data["pbirs_reports"])}')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
