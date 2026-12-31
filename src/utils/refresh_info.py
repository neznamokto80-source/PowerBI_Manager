#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Извлечение причины ошибки и времени работы обновления.

Работает с записями истории Power BI (serviceExceptionJson и др.)
и с планами обновления PBIRS (History / ErrorMessage).
Для интерфейса и уведомлений есть краткий и подробный текст ошибки.
"""

import html as html_lib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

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
_TIME_KEYS = ('startTime', 'endTime', 'StartTime', 'EndTime', 'LastRunTime', 'time')
_KEY_LABELS = {
    'clusteruri': 'URI кластера',
    'clusterurl': 'URI кластера',
    'cluster': 'Кластер',
    'activityid': 'Идентификатор действия',
    'requestid': 'Идентификатор запроса',
    'time': 'Время',
    'timestamp': 'Время',
    'datasourcename': 'Источник данных',
    'datasource': 'Источник данных',
    'datasourceid': 'ID источника данных',
    'tablename': 'Таблица',
    'table': 'Таблица',
    'httpstatuscode': 'HTTP-код',
    'code': 'Код ошибки',
    'errorcode': 'Код ошибки',
}
_CONTEXT_LABELS = (
    ('requestId', 'Идентификатор запроса'),
    ('activityId', 'Идентификатор действия'),
    ('clusterUri', 'URI кластера'),
    ('Type', 'Тип'),
    ('CacheRefreshPlanID', 'ID плана обновления'),
    ('LastRunTime', 'Последний запуск'),
)
_MAX_REASON_LEN = 500
_MAX_DETAIL_LEN = 6000
_ERROR_CODE_HINTS = {
    'ModelRefreshFailed_CredentialsNotSpecified':
        'Не указаны учетные данные для источника данных. '
        'Задайте учетные данные в параметрах датасета.',
    'ModelRefreshDisabled_CredentialNotSpecified':
        'Обновление отключено: не указаны учетные данные '
        'для источника данных.',
    'ModelRefreshFailed_CredentialsNotValid':
        'Учетные данные источника данных недействительны. '
        'Проверьте логин и пароль.',
    'ModelRefreshFailed_Timeout': 'Истекло время ожидания обновления.',
    'ModelRefreshFailed_DatasourceNotFound': 'Источник данных не найден.',
}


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


def _clean_text(value) -> str:
    """Убирает HTML-разметку и лишние пробелы, сохраняет строки."""
    if value is None or isinstance(value, (dict, list)):
        return ''
    text = html_lib.unescape(str(value))
    text = re.sub(r'(?i)<br\s*/?>', '\n', text)
    text = re.sub(r'(?i)</(p|div|li|tr|h\d)\s*>', '\n', text)
    text = re.sub(r'(?i)<li[^>]*>', '• ', text)
    text = re.sub(
        r'(?i)</?(?:p|div|span|b|strong|i|em|u|a|li|ul|ol|table|thead|tbody|'
        r'tr|td|th|h[1-6]|pre|code|font|img|hr|blockquote|small|sub|sup)'
        r'(?:\s[^<>]*)?/?>',
        ' ', text,
    )
    lines = []
    for line in text.replace('\r', '\n').split('\n'):
        line = re.sub(r'[ \t\xa0]+', ' ', line).strip()
        line = re.sub(r'\s+([:;,.!?)])', r'\1', line)
        if line:
            lines.append(line)
    return '\n'.join(lines)


def _format_time(value) -> str:
    text = _clean_text(value)
    if not text:
        return ''
    parsed = _parse_dt(value)
    if parsed is not None:
        return parsed.strftime('%d.%m.%Y %H:%M:%S')
    return text


def _format_context_value(key: str, value) -> str:
    if key in _TIME_KEYS:
        return _format_time(value)
    return _clean_text(value)


# ---------- Краткий текст ошибки ----------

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
            'code', 'Code', 'errorCode', 'ErrorCode',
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
    """Возвращает краткую причину ошибки обновления или пустую строку."""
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


# ---------- Подробный текст ошибки ----------

def _add_message(messages: List[str], text: str, seen: set) -> None:
    cleaned = _clean_text(text)
    if not cleaned:
        return
    if cleaned not in seen:
        seen.add(cleaned)
        messages.append(cleaned)


def _add_field(fields: List[Tuple[str, str]], label: str, value,
               seen: set) -> None:
    cleaned = _clean_text(value) if not isinstance(value, str) else _clean_text(value)
    if not cleaned:
        return
    key = f"{label}|{cleaned}"
    if key in seen:
        return
    seen.add(key)
    fields.append((label, cleaned))


def _parameter_value(value):
    if isinstance(value, dict):
        if 'value' in value:
            return value.get('value')
        if 'Value' in value:
            return value.get('Value')
    return value


def _parse_error_object(obj, messages: List[str], fields: List[Tuple[str, str]],
                        seen: set, depth: int = 0) -> None:
    if obj is None or depth > 8:
        return
    if isinstance(obj, str):
        _add_message(messages, obj, seen)
        return
    if isinstance(obj, list):
        for item in obj:
            _parse_error_object(item, messages, fields, seen, depth + 1)
        return
    if isinstance(obj, dict):
        # Обёртка параметра вида {"type": 1, "value": "..."}
        if 'value' in obj and len(obj) <= 3 and 'type' in obj:
            _parse_error_object(obj.get('value'), messages, fields, seen, depth + 1)
            return
        for key, value in obj.items():
            if value in (None, '', [], {}):
                continue
            low = str(key).lower()
            if low in ('message', 'errormessage', 'error_message',
                       'exceptionmessage', 'reason'):
                _parse_error_object(_parameter_value(value), messages,
                                    fields, seen, depth + 1)
            elif low in ('code', 'errorcode'):
                if isinstance(value, (dict, list)):
                    _parse_error_object(value, messages, fields, seen, depth + 1)
                else:
                    hint = _ERROR_CODE_HINTS.get(_as_text(value))
                    if hint:
                        _add_message(messages, hint, seen)
                    _add_field(fields, 'Код ошибки', value, seen)
            elif low in ('parameters', 'properties'):
                if isinstance(value, dict):
                    for pname, pvalue in value.items():
                        p_low = str(pname).lower()
                        scalar = _parameter_value(pvalue)
                        if isinstance(scalar, (dict, list)):
                            _parse_error_object(scalar, messages, fields,
                                                seen, depth + 1)
                        elif p_low in ('message', 'errormessage', 'error_message'):
                            _add_message(messages, _as_text(scalar), seen)
                        else:
                            label = _KEY_LABELS.get(p_low, str(pname))
                            _add_field(fields, label, scalar, seen)
                else:
                    _parse_error_object(value, messages, fields, seen, depth + 1)
            elif low in ('details', 'detail', 'errors', 'error', 'innererror',
                         'pbi.error', 'value', 'exception'):
                parsed = _parse_nested(value)
                if parsed is not None:
                    _parse_error_object(parsed, messages, fields, seen, depth + 1)
                else:
                    _add_message(messages, _as_text(value), seen)
            elif low in _KEY_LABELS:
                if isinstance(value, (dict, list)):
                    _parse_error_object(value, messages, fields, seen, depth + 1)
                else:
                    _add_field(fields, _KEY_LABELS[low], value, seen)
            elif low in ('type', 'severity'):
                continue
            else:
                if isinstance(value, (dict, list)):
                    _parse_error_object(value, messages, fields, seen, depth + 1)
                elif not isinstance(value, (int, float, bool)):
                    text = _clean_text(value)
                    if text and len(text) <= 1000:
                        _add_field(fields, str(key), text, seen)
        return


def _compose_details(messages: List[str], fields: List[Tuple[str, str]]) -> str:
    lines: List[str] = []
    for message in messages:
        for part in _clean_text(message).splitlines():
            if part and part not in lines:
                lines.append(part)
    for label, value in fields:
        cleaned = _clean_text(value)
        if not cleaned:
            continue
        parts = cleaned.splitlines()
        line = f"{label}: {parts[0]}"
        if line not in lines:
            lines.append(line)
        for part in parts[1:]:
            if part and part not in lines:
                lines.append(part)
    return '\n'.join(lines)


def extract_refresh_error_details(entry) -> str:
    """Подробный текст ошибки: сообщение, код, параметры, ID, время."""
    if not entry:
        return ''
    source = entry if isinstance(entry, dict) else {}
    raw_values = []
    if isinstance(entry, str):
        raw_values.append(entry)
    elif isinstance(entry, dict):
        for key in _ERROR_KEYS:
            value = entry.get(key)
            if value not in (None, ''):
                raw_values.append(value)
                break
    messages: List[str] = []
    fields: List[Tuple[str, str]] = []
    seen: set = set()
    for raw in raw_values:
        parsed = _parse_nested(raw)
        _parse_error_object(parsed if parsed is not None else raw,
                            messages, fields, seen)
    has_error = bool(messages or fields)
    if not has_error:
        return ''
    if isinstance(entry, dict):
        for key, label in _CONTEXT_LABELS:
            value = entry.get(key)
            if value in (None, ''):
                continue
            if any(item[0] == label for item in fields):
                continue
            formatted = _format_context_value(key, value)
            _add_field(fields, label, formatted, seen)
    return _compose_details(messages, fields)[:_MAX_DETAIL_LEN]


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


def extract_cloud_refresh_details(dataset) -> str:
    """Подробности последнего сбоя датасета (облако)."""
    if not isinstance(dataset, dict):
        return ''
    entry = dataset.get('last_refresh')
    if not isinstance(entry, dict):
        entry = {}
    details = extract_refresh_error_details(entry)
    if not details and dataset.get('last_refresh_error'):
        details = extract_refresh_error_details(dataset.get('last_refresh_error'))
    if not details:
        return ''
    extra_lines = []
    moment = entry.get('endTime') or entry.get('startTime')
    if moment and 'Время:' not in details:
        formatted = _format_time(moment)
        if formatted:
            extra_lines.append(f"Время: {formatted}")
    request_id = _clean_text(entry.get('requestId'))
    if request_id and 'Идентификатор запроса:' not in details:
        extra_lines.append(f"Идентификатор запроса: {request_id}")
    if extra_lines:
        details = (details + '\n' + '\n'.join(extra_lines)).strip()
    return details


def extract_cloud_refresh_info(dataset) -> Tuple[str, Optional[float]]:
    """Причина ошибки (подробно) и время работы последнего обновления (облако)."""
    if not isinstance(dataset, dict):
        return '', None
    entry = dataset.get('last_refresh')
    if not isinstance(entry, dict):
        entry = {}
    duration = extract_refresh_duration(entry)
    return extract_cloud_refresh_details(dataset), duration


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


def _latest_plan_and_history(report) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Возвращает последний план обновления и его последнюю запись истории."""
    if not isinstance(report, dict):
        return {}, {}
    plans = report.get('RefreshPlansList')
    if not isinstance(plans, list):
        return {}, latest_plan_history(report)
    best_plan: Dict[str, Any] = {}
    best_hist: Dict[str, Any] = {}
    best_time = None
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        for hist in plan.get('History') or []:
            if not isinstance(hist, dict):
                continue
            moment = _parse_dt(_first(hist, ('endTime', 'EndTime', 'startTime', 'StartTime')))
            if not best_hist or (moment and (best_time is None or moment > best_time)):
                best_hist = hist
                best_plan = plan
                if moment is not None:
                    best_time = moment
    return best_plan, best_hist


_FAILURE_WORDS = ('fail', 'error', 'abort', 'cancel', 'ошибка', 'сбой', 'отмен')


def _is_failure_status(value) -> bool:
    text = str(value or '').strip().lower()
    return bool(text) and any(word in text for word in _FAILURE_WORDS)


def extract_pbirs_refresh_details(report) -> str:
    """Максимально подробный текст сбоя обновления отчёта PBIRS."""
    if not isinstance(report, dict):
        return ''
    plan, history = _latest_plan_and_history(report)
    error_blocks: List[str] = []
    for block in (
        extract_refresh_error_details(report),
        extract_refresh_error_details(plan) if plan else '',
        extract_refresh_error_details(history) if history else '',
    ):
        if block and block not in error_blocks:
            error_blocks.append(block)
    has_error = bool(error_blocks) or any(
        _is_failure_status(src.get('Status') or src.get('LastStatus'))
        for src in (history, plan, report) if isinstance(src, dict)
    )
    if not has_error:
        return ''
    context_blocks: List[str] = []
    plan_name = _clean_text(plan.get('Description') or plan.get('Name') or '') if plan else ''
    if plan_name:
        context_blocks.append(f"План обновления: {plan_name}")
    if history:
        hist_status = _clean_text(history.get('Status') or '')
        if hist_status:
            context_blocks.append(f"Статус запуска: {hist_status}")
        for key, label in (
            ('StartTime', 'Начало запуска'), ('startTime', 'Начало запуска'),
            ('EndTime', 'Окончание запуска'), ('endTime', 'Окончание запуска'),
        ):
            if key in history and history.get(key) not in (None, ''):
                context_blocks.append(f"{label}: {_format_time(history.get(key))}")
    if not error_blocks:
        status_text = _clean_text(
            (history or {}).get('Status')
            or (plan or {}).get('Status')
            or report.get('LastStatus') or ''
        )
        if status_text:
            context_blocks.insert(0, f"Статус запуска: {status_text}")
    blocks = error_blocks + context_blocks
    return '\n'.join(block for block in blocks if block)[:_MAX_DETAIL_LEN]


def extract_pbirs_refresh_info(report) -> Tuple[str, Optional[float]]:
    """Подробная причина ошибки и время работы последнего обновления PBIRS."""
    if not isinstance(report, dict):
        return '', None
    history = latest_plan_history(report)
    error = extract_pbirs_refresh_details(report)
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
        if '\n' in error_text:
            lines.append("Причина:")
            for part in error_text.splitlines():
                lines.append(f"  {part}")
        else:
            lines.append(f"Причина: {error_text}")
    if duration_sec is not None:
        lines.append(f"Время работы: {format_duration(duration_sec)}")
    return '\n'.join(lines)
