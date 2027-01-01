#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диспетчер уведомлений: собирает сводку и отправляет в Telegram и/или Email.
В сообщениях есть статусы обновления, при сбоях — причина, время работы
и время последнего обновления.
"""

import html as html_lib
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from src.core.settings_manager import SettingsManager
from src.utils.refresh_info import (
    extract_cloud_refresh_info, extract_pbirs_refresh_info,
)
from src.utils.stats_calculator import (
    _parse_dt, calc_refresh_state, format_duration, is_failed_status,
)
from src.utils.telegram_client import TelegramClient
from src.utils.mailer import EmailSender

logger = logging.getLogger(__name__)

_MAX_FAILURES = 30
_MAX_STATUSES = 50


def _format_moment(value) -> str:
    """Форматирует время последнего обновления для сообщения."""
    if not value:
        return ''
    text = str(value).strip()
    if not text:
        return ''
    if ' в ' in text or text.lower() in ('никогда', 'не запускался'):
        return text
    parsed = _parse_dt(value)
    if parsed is not None:
        return parsed.strftime('%d.%m.%Y %H:%M')
    return text


def collect_failed_details(items, mode: str = 'service') -> List[Dict[str, Any]]:
    """Список сбоев обновления: имя, статус, причина, длительность, время."""
    result: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if mode == 'server':
            status = str(item.get('LastStatus', '') or '')
            if not is_failed_status(status):
                continue
            name = str(item.get('Name') or 'Без имени')
            error, duration = extract_pbirs_refresh_info(item)
            last_run = _format_moment(
                item.get('LastRunDisplayFull')
                or item.get('LastRunDisplay')
                or item.get('LastRunTime')
            )
        else:
            last = item.get('last_refresh')
            last = last if isinstance(last, dict) else {}
            name = str(item.get('name') or 'Без имени')
            status = str(item.get('status') or last.get('status') or '')
            last_status = str(last.get('status') or '')
            if not is_failed_status(status) and not is_failed_status(last_status):
                continue
            if not status:
                status = last_status or 'Failed'
            error, duration = extract_cloud_refresh_info(item)
            last_run = _format_moment(
                last.get('endTime') or last.get('startTime')
                or item.get('lastRefreshTime')
            )
        result.append({
            'name': name,
            'status': status,
            'error': str(error or ''),
            'duration_sec': duration,
            'last_run': last_run,
        })
    return result


def collect_status_details(items, mode: str = 'service') -> List[Dict[str, Any]]:
    """Статусы всех объектов: имя, статус, время последнего обновления, длительность."""
    result: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if mode == 'server':
            name = str(item.get('Name') or 'Без имени')
            status = str(item.get('LastStatus') or 'Не запускался')
            _error, duration = extract_pbirs_refresh_info(item)
            last_run = _format_moment(
                item.get('LastRunDisplayFull')
                or item.get('LastRunDisplay')
                or item.get('LastRunTime')
            )
        else:
            last = item.get('last_refresh')
            last = last if isinstance(last, dict) else {}
            name = str(item.get('name') or 'Без имени')
            status = str(item.get('status') or last.get('status') or '—')
            _error, duration = extract_cloud_refresh_info(item)
            last_run = _format_moment(
                last.get('endTime') or last.get('startTime')
                or item.get('lastRefreshTime')
            )
        result.append({
            'name': name,
            'status': status,
            'duration_sec': duration,
            'last_run': last_run,
        })
    return result


def format_failure_details(details, html_mode: bool = False,
                           limit: int = _MAX_FAILURES) -> List[str]:
    """Строки описания сбоев для письма или сообщения."""
    def esc(text):
        return html_lib.escape(str(text)) if html_mode else str(text)

    lines: List[str] = []
    for detail in list(details or [])[:limit]:
        name = esc(detail.get('name', ''))
        status = esc(detail.get('status', ''))
        if html_mode:
            lines.append(f"• <b>{name}</b> — {status}")
        else:
            lines.append(f"• {name} — {status}")
        error = str(detail.get('error') or '').strip()
        if error:
            error_lines = error.splitlines()
            lines.append(f"    Причина: {esc(error_lines[0])}")
            for extra_line in error_lines[1:]:
                lines.append(f"      {esc(extra_line)}")
        last_run = str(detail.get('last_run') or '').strip()
        if last_run:
            lines.append(f"    Последнее обновление: {esc(last_run)}")
        duration = detail.get('duration_sec')
        if duration is not None:
            lines.append(f"    Время работы: {esc(format_duration(duration))}")
    total = len(details or [])
    if total > limit:
        lines.append(f"… и ещё {total - limit}")
    return lines


def build_error_notification(items, mode: str = 'service', html_mode: bool = False,
                             details=None) -> str:
    """Строит текст уведомления о новых ошибках обновления."""
    failures = details if details is not None else collect_failed_details(items, mode)
    if not failures:
        return ''
    title = '⚠ Новые ошибки обновления:'
    head = f"<b>{html_lib.escape(title)}</b>" if html_mode else title
    return '\n'.join([head] + format_failure_details(failures, html_mode))


def build_daily_summary(app, html_mode: bool = False,
                        include_all_statuses: bool = False) -> str:
    """Строит текст сводки за текущие сутки по текущим данным приложения."""
    mode = getattr(app, 'current_mode', 'service') or 'service'
    if mode == 'server':
        items = getattr(app, 'pbirs_reports', []) or []
    else:
        items = getattr(app, 'datasets', []) or []
    stats = calc_refresh_state(items, mode)
    title_kind = 'PBIRS' if mode == 'server' else 'Power BI Service'

    today = datetime.now().strftime('%d.%m.%Y')
    avg = format_duration(stats.get('avg_duration_sec'))
    failures = collect_failed_details(items, mode)

    def esc(text):
        return html_lib.escape(str(text)) if html_mode else str(text)

    if html_mode:
        bold = lambda s: f"<b>{esc(s)}</b>"
    else:
        bold = lambda s: esc(s)

    lines = [
        f"{bold('Сводка Power BI Monitor')} — {esc(title_kind)}, {esc(today)}",
        f"{bold('Всего:')} {stats['total']}",
        f"{bold('Обновилось сегодня:')} {stats['refreshed']}",
        f"{bold('Не обновилось:')} {stats['not_refreshed']}",
        f"{bold('Нет расписания:')} {stats['no_schedule']}",
        f"{bold('Сегодня успешно:')} {stats['today_ok']}",
        f"{bold('Сегодня с ошибками:')} {stats['today_failed']}",
        f"{bold('Средняя длительность:')} {esc(avg)}",
    ]
    if failures:
        lines.append(bold(f'Сбои обновления ({len(failures)}):'))
        lines.extend(format_failure_details(failures, html_mode))
    else:
        lines.append('Ошибок последнего обновления нет.')

    if include_all_statuses:
        statuses = collect_status_details(items, mode)
        if statuses:
            lines.append(bold(f'Статусы обновления ({len(statuses)}):'))
            for detail in statuses[:_MAX_STATUSES]:
                line = f"• {esc(detail['name'])} — {esc(detail['status'])}"
                extra = []
                if detail.get('last_run'):
                    extra.append(f"обновлено: {esc(detail['last_run'])}")
                if detail.get('duration_sec') is not None:
                    extra.append(
                        f"время: {esc(format_duration(detail['duration_sec']))}"
                    )
                if extra:
                    line += " (" + ", ".join(extra) + ")"
                lines.append(line)
            if len(statuses) > _MAX_STATUSES:
                lines.append(f"… и ещё {len(statuses) - _MAX_STATUSES}")

    return '\n'.join(lines)


def _target_channels(notify_section: Dict) -> list:
    channel = notify_section.get('channel', 'telegram')
    if channel == 'both':
        return ['telegram', 'email']
    if channel == 'email':
        return ['email']
    return ['telegram']


def send_telegram(token: str, chat_id: str, text: str, parse_mode: str = 'HTML',
                  timeout: int = 15) -> Tuple[bool, str]:
    try:
        client = TelegramClient(token, timeout=timeout)
        client.send_message(chat_id, text, parse_mode=parse_mode)
        return True, 'отправлено'
    except Exception as e:
        logger.error("Ошибка отправки в Telegram: %s", e)
        return False, str(e)


def send_email(config: Dict, subject: str, body_text: str, body_html: Optional[str] = None) -> Tuple[bool, str]:
    try:
        EmailSender(config).send(subject, body_text, body_html)
        return True, 'отправлено'
    except Exception as e:
        logger.error("Ошибка отправки Email: %s", e)
        return False, str(e)


def send_event_message(settings, subject: str, plain: str, html_text: str,
                       log=None) -> Dict[str, Tuple[bool, str]]:
    """Отправляет событийное сообщение в выбранные каналы (Telegram/Email)."""
    tg = settings.section('telegram')
    em = settings.section('email')
    notify = settings.section('notify')
    results: Dict[str, Tuple[bool, str]] = {}
    for ch in _target_channels(notify):
        if ch == 'telegram':
            if not tg.get('enabled'):
                results['telegram'] = (False, 'рассылка в Telegram отключена')
                continue
            if not tg.get('bot_token') or not tg.get('chat_id'):
                results['telegram'] = (False, 'не заданы токен бота или Chat ID')
                continue
            results['telegram'] = send_telegram(
                tg.get('bot_token', ''), tg.get('chat_id', ''), html_text,
                tg.get('parse_mode', 'HTML')
            )
        elif ch == 'email':
            if not em.get('enabled'):
                results['email'] = (False, 'рассылка на Email отключена')
                continue
            if not em.get('smtp_host') or not em.get('to'):
                results['email'] = (False, 'не заданы SMTP-сервер или получатель')
                continue
            prefix = em.get('subject_prefix', '[Power BI Monitor]')
            results['email'] = send_email(
                em, f"{prefix} {subject}", plain,
                html_text.replace('\n', '<br>')
            )
        ok, msg = results.get(ch, (False, ''))
        if log:
            mark = '✓' if ok else '✗'
            log(f"{mark} Уведомление «{subject}» ({ch}): {msg}")
    return results


def build_success_notification(details, html_mode: bool = False) -> str:
    """Строит текст уведомления об успешном завершении обновления."""
    if not details:
        return ''
    def esc(text):
        return html_lib.escape(str(text)) if html_mode else str(text)
    title = '✓ Обновление завершено:'
    head = f"<b>{html_lib.escape(title)}</b>" if html_mode else title
    lines = [head]
    for detail in details:
        name = esc(detail.get('name', ''))
        last_run = str(detail.get('last_run') or '').strip()
        duration = detail.get('duration_sec')
        parts = []
        if last_run:
            parts.append(f"время: {esc(last_run)}")
        if duration is not None:
            parts.append(f"длительность: {esc(format_duration(duration))}")
        if html_mode:
            lines.append(f"• <b>{name}</b>" + (f" — {', '.join(parts)}" if parts else ''))
        else:
            lines.append(f"• {name}" + (f" — {', '.join(parts)}" if parts else ''))
    return '\n'.join(lines)


def send_summary(app, channels=None) -> Dict[str, Tuple[bool, str]]:
    """Отправляет сводку в настроенные каналы. Возвращает результат по каналам."""
    settings = SettingsManager()
    tg = settings.section('telegram')
    em = settings.section('email')
    notify = settings.section('notify')
    target = channels or _target_channels(notify)
    results = {}

    include_all = bool(notify.get('include_all_statuses', False))
    plain = build_daily_summary(app, html_mode=False, include_all_statuses=include_all)
    html_text = build_daily_summary(app, html_mode=True, include_all_statuses=include_all)
    subject = f"{em.get('subject_prefix', '[Power BI Monitor]')} Сводка за {datetime.now().strftime('%d.%m.%Y')}"

    log = getattr(app, 'log_message', None)

    for ch in target:
        if ch == 'telegram':
            if not tg.get('enabled'):
                results['telegram'] = (False, 'рассылка в Telegram отключена')
                continue
            if not tg.get('bot_token') or not tg.get('chat_id'):
                results['telegram'] = (False, 'не заданы токен бота или Chat ID')
                continue
            ok, msg = send_telegram(
                tg.get('bot_token', ''), tg.get('chat_id', ''), html_text,
                tg.get('parse_mode', 'HTML')
            )
            results['telegram'] = (ok, msg)
        elif ch == 'email':
            if not em.get('enabled'):
                results['email'] = (False, 'рассылка на Email отключена')
                continue
            if not em.get('smtp_host') or not em.get('to'):
                results['email'] = (False, 'не заданы SMTP-сервер или получатель')
                continue
            ok, msg = send_email(em, subject, plain, html_text.replace('\n', '<br>'))
            results['email'] = (ok, msg)

        if log:
            ok, msg = results.get(ch, (False, ''))
            mark = '✓' if ok else '✗'
            log(f"{mark} Рассылка ({ch}): {msg}")

    return results
