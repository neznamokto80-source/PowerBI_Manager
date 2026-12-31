#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Построение прямых ссылок на датасеты и отчёты (облако и PBIRS).
"""

from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote


def cloud_dataset_url(workspace_id: str, dataset_id: str) -> Optional[str]:
    if not workspace_id or not dataset_id:
        return None
    return f"https://app.powerbi.com/groups/{workspace_id}/datasets/{dataset_id}"


def cloud_report_url(workspace_id: str, report_id: str) -> Optional[str]:
    if not workspace_id or not report_id:
        return None
    return f"https://app.powerbi.com/groups/{workspace_id}/reports/{report_id}"


def find_dataset_reports(reports: Optional[Iterable[Dict[str, Any]]],
                         dataset_id: str) -> List[Dict[str, Any]]:
    """Находит отчёты облака, связанные с датасетом."""
    if not reports or not dataset_id:
        return []
    found = []
    for report in reports:
        if not isinstance(report, dict):
            continue
        if str(report.get('datasetId') or '') != str(dataset_id):
            continue
        if not report.get('id') and not report.get('webUrl'):
            continue
        found.append(report)
    found.sort(key=lambda r: (
        str(r.get('name') or '').lower(), str(r.get('id') or '')
    ))
    return found


def cloud_dataset_link(workspace_id: str, dataset_id: str,
                       reports: Optional[Iterable[Dict[str, Any]]] = None) -> Optional[str]:
    """Ссылка на отчёт датасета в облаке, а если отчёта нет — на датасет."""
    matches = find_dataset_reports(reports, dataset_id)
    if matches:
        first = matches[0]
        url = str(first.get('webUrl') or '').strip()
        if not url:
            url = cloud_report_url(
                workspace_id or str(first.get('workspaceId') or ''),
                str(first.get('id') or ''),
            ) or ''
        if url:
            return url
    return cloud_dataset_url(workspace_id, dataset_id)


CLOUD_TYPE_LABELS = {'report': 'Отчёт', 'dataset': 'Датасет'}


def cloud_object_rows(datasets: Optional[Iterable[Dict[str, Any]]],
                       type_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """Строки облачной таблицы: все связанные отчёты и сам датасет.

    type_filter: 'report' — только отчёты, 'dataset' — только датасеты,
    None или другое значение — все строки.
    """
    if type_filter not in ('report', 'dataset'):
        type_filter = None
    rows: List[Dict[str, Any]] = []
    for ds in datasets or []:
        if not isinstance(ds, dict):
            continue
        workspace_id = str(ds.get('workspaceId') or ds.get('workspace_id') or '')
        dataset_id = str(ds.get('id') or ds.get('datasetId') or '')
        reports = find_dataset_reports(ds.get('cloud_reports'), dataset_id)
        if type_filter in (None, 'report'):
            for report in reports:
                report_ws = str(report.get('workspaceId') or workspace_id)
                url = str(report.get('webUrl') or '').strip()
                if not url:
                    url = cloud_report_url(
                        report_ws, str(report.get('id') or '') ) or ''
                rows.append({
                    'dataset': ds,
                    'report': report,
                    'type': 'report',
                    'name': str(report.get('name') or 'Без имени'),
                    'url': url,
                })
        if type_filter in (None, 'dataset'):
            rows.append({
                'dataset': ds,
                'report': None,
                'type': 'dataset',
                'name': str(ds.get('name') or 'Без имени'),
                'url': cloud_dataset_url(workspace_id, dataset_id) or '',
            })
    return rows


def attach_cloud_report_links(datasets: List[Dict[str, Any]],
                              reports_by_workspace: Dict[str, List[Dict[str, Any]]]) -> None:
    """Добавляет к датасетам ссылки и данные связанных отчётов облака."""
    for dataset in datasets or []:
        if not isinstance(dataset, dict):
            continue
        workspace_id = str(
            dataset.get('workspace_id') or dataset.get('workspaceId') or ''
        )
        reports = (reports_by_workspace or {}).get(workspace_id) or []
        matches = find_dataset_reports(reports, str(dataset.get('id') or ''))
        if not matches:
            continue
        first = matches[0]
        url = str(first.get('webUrl') or '').strip()
        if not url:
            url = cloud_report_url(
                workspace_id or str(first.get('workspaceId') or ''),
                str(first.get('id') or ''),
            ) or ''
        dataset['cloud_reports'] = matches
        dataset['report_id'] = str(first.get('id') or '')
        dataset['report_name'] = str(first.get('name') or '')
        if url:
            dataset['report_url'] = url


def pbirs_base_url(client) -> Optional[str]:
    """Возвращает базовый URL сервера без /api/v2.0."""
    if client is None:
        return None
    base = getattr(client, 'base_url', None) or getattr(client, 'server_url', None)
    if not base:
        return None
    base = str(base).replace('/api/v2.0', '').rstrip('/')
    return base


def pbirs_report_url(base_url: Optional[str], path: str, report_type: str = 'PowerBIReports') -> Optional[str]:
    """Строит ссылку на отчёт в веб-интерфейсе PBIRS."""
    if not base_url or not path:
        return None
    path = str(path)
    if not path.startswith('/'):
        path = '/' + path
    encoded = quote(path, safe='/')
    if report_type == 'PowerBIReports':
        # Формат PBIRS: http://server/Reports/powerbi/Папка/Отчёт
        return f"{base_url}/powerbi{encoded}"
    # Paginated / SSRS report
    return f"{base_url}/Reports/Pages/Report.aspx?ItemPath={quote(path)}"
