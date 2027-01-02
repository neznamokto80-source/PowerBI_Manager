# -*- coding: utf-8 -*-
"""Русские подписи статусов, типов и времени для таблиц."""

from datetime import datetime

_STATUS_MAP = {
    'completed': 'Завершено',
    'complete': 'Завершено',
    'success': 'Завершено',
    'succeeded': 'Завершено',
    'ok': 'Завершено',
    'failed': 'Ошибка',
    'failure': 'Ошибка',
    'error': 'Ошибка',
    'in progress': 'Выполняется',
    'inprogress': 'Выполняется',
    'in_progress': 'Выполняется',
    'processing': 'Выполняется',
    'running': 'Выполняется',
    'executing': 'Выполняется',
    'refreshing': 'Выполняется',
    'cancelled': 'Отменено',
    'canceled': 'Отменено',
    'no data': 'Нет данных',
    'not available': 'Нет данных',
    'disabled': 'Выключено',
    'unknown': 'Неизвестно',
    'not started': 'Не запускался',
    'never': 'Никогда',
    'scheduled': 'Запланировано',
    'on demand': 'По запросу',
    'manual': 'Вручную',
}

_TYPE_MAP = {
    'scheduled': 'По расписанию',
    'manual': 'Вручную',
    'on demand': 'По запросу',
    'ondemand': 'По запросу',
    'power bi': 'Отчёт Power BI',
    'power bi report': 'Отчёт Power BI',
    'powerbi': 'Отчёт Power BI',
    'paginated': 'Отчёт SSRS',
    'paginated report': 'Отчёт SSRS',
    'linked report': 'Связанный отчёт',
    'linkedreport': 'Связанный отчёт',
    'report': 'Отчёт',
    'dataset': 'Набор данных',
    'data': 'Данные',
    'unknown': 'Неизвестно',
}


def ru_status(value):
    """Переводит статус обновления на русский."""
    text = str(value or '').strip()
    if not text:
        return ''
    return _STATUS_MAP.get(text.casefold(), text)


def ru_type(value):
    """Переводит тип обновления или отчёта на русский."""
    text = str(value or '').strip()
    if not text:
        return ''
    return _TYPE_MAP.get(text.casefold(), text)


_WEEKDAYS = {
    'monday': 'Понедельник',
    'tuesday': 'Вторник',
    'wednesday': 'Среда',
    'thursday': 'Четверг',
    'friday': 'Пятница',
    'saturday': 'Суббота',
    'sunday': 'Воскресенье',
}

_TIMEZONES = {
    'utc': 'UTC',
    'russian standard time': 'Москва (UTC+03:00)',
    'ekaterinburg standard time': 'Екатеринбург (UTC+05:00)',
    'central asia standard time': 'Центральная Азия (UTC+06:00)',
    'w. europe standard time': 'Западная Европа (UTC+01:00)',
    'central european standard time': 'Центральная Европа (UTC+01:00)',
    'gmt standard time': 'Лондон (UTC+00:00)',
    'eastern standard time': 'Восточная Америка (UTC-05:00)',
    'pacific standard time': 'Западная Америка (UTC-08:00)',
}


def ru_weekday(value):
    """Переводит день недели (Monday и т.п.) на русский."""
    text = str(value or '').strip()
    return _WEEKDAYS.get(text.casefold(), text)


def ru_timezone(value):
    """Показывает часовой пояс понятным текстом."""
    text = str(value or '').strip()
    if not text:
        return ''
    mapped = _TIMEZONES.get(text.casefold())
    if mapped:
        return mapped
    upper = text.upper()
    if upper.startswith('UTC') or upper.startswith('GMT'):
        return upper.replace('GMT', 'UTC')
    return text


def format_history_time(value):
    """Форматирует ISO-время как «01.01.2027 02:45»."""
    text = str(value or '').strip()
    if not text or text in ('—', '-'):
        return text or '—'
    normalized = text.replace('Z', '+00:00')
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        try:
            from dateutil import parser as date_parser
            dt = date_parser.parse(text)
        except Exception:
            return text
    try:
        if dt.tzinfo is not None:
            dt = dt.astimezone()
    except Exception:
        pass
    return dt.strftime('%d.%m.%Y %H:%M')
