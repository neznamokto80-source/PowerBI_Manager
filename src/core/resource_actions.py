#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Общий слой операций для двух режимов (облако и сервер).

Один набор действий: список, статус, обновить, скачать.
Ресурс приводится к словарю {'id', 'name', 'status', 'mode', 'raw'}.
"""

from typing import Any, Dict, List

MODE_SERVICE = 'service'
MODE_SERVER = 'server'


def normalize_resource(item: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Приводит датасет облака или отчёт PBIRS к общему виду."""
    item = item or {}
    if mode == MODE_SERVER:
        return {
            'id': item.get('Id') or item.get('id') or '',
            'name': item.get('Name') or item.get('name') or 'Без имени',
            'status': item.get('LastStatus') or item.get('status') or '',
            'mode': MODE_SERVER,
            'raw': item,
        }
    return {
        'id': item.get('id') or '',
        'name': item.get('name') or 'Без имени',
        'status': item.get('status') or '',
        'mode': MODE_SERVICE,
        'raw': item,
    }


def list_resources(main_window) -> List[Dict[str, Any]]:
    """Список ресурсов текущего режима в общем виде."""
    mode = getattr(main_window, 'current_mode', MODE_SERVICE)
    if mode == MODE_SERVER:
        items = getattr(main_window, 'pbirs_reports', None) or []
    else:
        items = getattr(main_window, 'datasets', None) or []
    return [normalize_resource(item, mode) for item in items]


def resource_status(main_window, resource_id: str) -> str:
    """Статус ресурса по его id. Пустая строка, если ресурс не найден."""
    for item in list_resources(main_window):
        if item['id'] == resource_id:
            return item['status']
    return ''


def refresh_resources(main_window, resources: List[Dict[str, Any]],
                      token=None) -> List[Dict[str, Any]]:
    """Запускает обновление ресурсов текущего режима сразу.

    Возвращает список итогов: {'id', 'name', 'ok', 'error'}.
    При отмене (token) поднимает TaskCancelled.
    """
    mode = getattr(main_window, 'current_mode', MODE_SERVICE)
    client = getattr(main_window, 'client', None)
    if client is None:
        raise ConnectionError("Нет подключения к серверу")
    results = []
    for item in resources or []:
        if token is not None:
            token.raise_if_cancelled()
        res = normalize_resource(item, mode)
        try:
            if mode == MODE_SERVER:
                plan_ids = []
                for plan in item.get('RefreshPlansList', []) or []:
                    pid = plan.get('Id') or plan.get('PlanId')
                    if pid:
                        plan_ids.append(pid)
                if not plan_ids:
                    results.append({'id': res['id'], 'name': res['name'],
                                    'ok': False, 'error': 'нет расписаний'})
                    continue
                for pid in plan_ids:
                    client.execute_cache_refresh_plan(pid)
            else:
                workspace_id = (item.get('workspaceId')
                                or getattr(main_window, 'current_workspace', None))
                manager = getattr(main_window, 'refresh_manager', None)
                if manager is None or not workspace_id:
                    raise ValueError("нет рабочей области")
                manager.trigger_manual_refresh(workspace_id, res['id'])
            results.append({'id': res['id'], 'name': res['name'],
                            'ok': True, 'error': ''})
        except Exception as exc:  # noqa: BLE001
            results.append({'id': res['id'], 'name': res['name'],
                            'ok': False, 'error': str(exc)})
    return results


def download_resource(main_window, resource: Dict[str, Any],
                      as_pbit: bool = False) -> bytes:
    """Скачивает содержимое отчёта PBIRS или отчёта облака.

    Для облака нужен ресурс-отчёт с ключом reportId (или id отчёта).
    """
    mode = getattr(main_window, 'current_mode', MODE_SERVICE)
    client = getattr(main_window, 'client', None)
    if client is None:
        raise ConnectionError("Нет подключения к серверу")
    resource = resource or {}
    if mode == MODE_SERVER:
        report_id = resource.get('Id') or resource.get('id')
        report_type = resource.get('ReportType') or resource.get('Type') or 'PowerBIReports'
        if hasattr(client, 'normalize_report_type'):
            report_type = client.normalize_report_type(report_type)
        return client.download_report_content(report_id, report_type)
    workspace_id = (resource.get('workspaceId')
                    or getattr(main_window, 'current_workspace', None))
    report_id = resource.get('reportId') or resource.get('id')
    if not (workspace_id and report_id and hasattr(client, 'export_report_pbix')):
        raise ValueError("Не указан отчёт или рабочая область")
    return client.export_report_pbix(workspace_id, report_id)
