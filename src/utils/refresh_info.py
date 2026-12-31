#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Извлечение причины ошибки и времени работы обновления.

Работает с записями истории Power BI (serviceExceptionJson и др.)
и с планами обновления PBIRS (History / ErrorMessage).
"""

import json
from typing import Any, Dict, Optional, Tuple

from src.utils.stats_calculator import _parse_dt, format_duration

_ERROR_KEYS = (
    'serviceExceptionJson', 'serviceException', 'errorMessage', 'ErrorMessage',
    'error_message', 'exceptionMessage', 'error', 'Error', 'message', 'Message',
    'details', 'Details', 'Detail',
)
_START_KEYS = ('startTime', 'StartTime', 'startTimeLocal')
_END_KEYS = ('endTime', 'EndTime', 'endTimeLocal')
_DURATION_KEYS = (
    'durationSeconds', 'DurationSeconds', 'lastDurationSec', 'LastDurationSec',
    'duration_sec',
)
_MAX_REASON_LEN = 500


def _first(mapping: Dict[str, Any], keys):
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ''):
            return value
    return None


def _parse_nested(value):
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text[:1] in '{[':
            try:
                return json.loads(text)
            except Exception:  # noqa: BLE001
                return text
        return text
    return None


def _as_text(value) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ''
    return str(value).strip()


def _extract_message(obj, depth: int = 0) -> str:
    """Достаёт читаемый текст ошибки из строки, списка или словаря."""
    if obj is None or depth > 5:
        return ''
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, list):
        parts = []
        for item in obj:
            text = _extract_message(item, depth + 1)
            if text and text not in parts:
                parts.append(text)
        return '; '.join(parts)
    if isinstance(obj, dict):
        code = _as_text(_first(obj, (
            'code', 'Code', 'errorCode', 'ErrorCode', 'errorCode',
        )))
        message = ''
        for key in (
            'message', 'Message', 'error', 'Error', 'reason', 'Reason',
            'detail', 'Detail', 'value', 'Value', 'innerError', 'innererror',
            'pbi.error',
        ):
            if key in obj and obj[key] not in (None, ''):
                message = _extract_message(obj[key], depth + 1)
                if message:
                    break
        if not message:
            details = _first(obj, ('details', 'Details'))
            if details is not None:
                message = _extract_message(details, depth + 1)
        if code and message:
            return f"{code}: {message}"
        return code or message
    return ''


def extract_refresh_error(entry) -> str:
    """Возвращает причину ошибки обновления или пустую строку."""
    if not entry:
        return ''
    if isinstance(entry, str):
        parsed = _parse_nested(entry)
        return _extract_message(parsed if parsed is not None else entry)[:_MAX_REASON_LEN]
    if not isinstance(entry, dict):
        return ''
    for key in _ERROR_KEYS:
        value = entry.get(key)
        if value in (None, ''):
            continue
        parsed = _parse_nested(value)
        parsed = parsed if parsed is not None else value
        message = _extract_message(parsed)
        if message:
            return message[:_MAX_REASON_LEN]
    return ''


def extract_refresh_duration(entry) -> Optional[float]:
    """Возвращает время работы обновления в секундах или None."""
    if not isinstance(entry, dict):
        return None
    for key in _DURATION_KEYS:
        value = entry.get(key)
        if value in (None, ''):
            continue
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            continue
    start = _parse_dt(_first(entry, _START_KEYS))
    end = _parse_dt(_first(entry, _END_KEYS))
    if start and end:
        try:
            return max(0.0, (end - start).total_seconds())
        except Exception:  # noqa: BLE001
            return None
    return None


def extract_cloud_refresh_info(dataset) -> Tuple[str, Optional[float]]:
    """Причина ошибки и время работы последнего обновления датасета (облако)."""
    if not isinstance(dataset, dict):
        return '', None
    entry = dataset.get('last_refresh')
    if not isinstance(entry, dict):
        entry = {}
    error = extract_refresh_error(entry)
    duration = extract_refresh_duration(entry)
    return error, duration


def latest_plan_history(source) -> Dict[str, Any]:
    """Последняя запись History из плана обновления или списка планов отчёта."""
    if not isinstance(source, dict):
        return {}
    best: Optional[Dict[str, Any]] = None
    best_time = None

    def consider(entries):
        nonlocal best, best_time
        for hist in entries or []:
            if not isinstance(hist, dict):
                continue
            moment = _parse_dt(_first(hist, ('endTime', 'EndTime', 'startTime', 'StartTime')))
            if best is None or (moment and (best_time is None or moment > best_time)):
                best = hist
                if moment is not None:
                    best_time = moment

    plans = source.get('RefreshPlansList')
    if isinstance(plans, list):
        for plan in plans:
            if isinstance(plan, dict):
                consider(plan.get('History'))
    else:
        consider(source.get('History'))
    return best or {}


def extract_pbirs_refresh_info(report) -> Tuple[str, Optional[float]]:
    """Причина ошибки и время работы последнего обновления отчёта PBIRS."""
    if not isinstance(report, dict):
        return '', None
    history = latest_plan_history(report)
    error = extract_refresh_error(report) or extract_refresh_error(history)
    duration = extract_refresh_duration(report)
    if duration is None:
        duration = extract_refresh_duration(history)
    return error, duration


def build_status_tooltip(status, error: str = '',
                         duration_sec: Optional[float] = None) -> str:
    """Строка подсказки для статуса: статус, причина ошибки, время работы."""
    lines = [f"Статус: {str(status or '').strip() or '—'}"]
    error_text = str(error or '').strip()
    if error_text:
        lines.append(f"Причина: {error_text}")
    if duration_sec is not None:
        lines.append(f"Время работы: {format_duration(duration_sec)}")
    return '\n'.join(lines)
