#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Управление рассылками: ручная отправка, периодическая отправка по расписанию,
уведомления по событиям (сбой обновления, завершение обновления, остановка
мониторинга).
"""

import logging
from datetime import datetime
from typing import Any, Dict, Optional

from PyQt5.QtCore import QTimer

from src.core.settings_manager import SettingsManager
from src.utils.notifier import (
    build_error_notification, build_success_notification,
    collect_failed_details, collect_status_details, send_email, send_event_message,
    send_summary, send_telegram,
)
from src.utils.stats_calculator import is_success_status

logger = logging.getLogger(__name__)

WEEKDAY_NAMES = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']


def normalize_schedule(schedule: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Приводит настройки периодической отправки к полному виду."""
    source = schedule if isinstance(schedule, dict) else {}
    freq = source.get('freq') or 'daily'
    if freq not in ('minutes', 'hours', 'daily', 'weekly', 'monthly'):
        freq = 'daily'
    try:
        interval = int(source.get('interval') or 1)
    except (TypeError, ValueError):
        interval = 1
    interval = max(1, interval)
    days = source.get('days')
    if not isinstance(days, list):
        days = list(range(7))
    days = sorted({int(d) for d in days if str(d).isdigit() and 0 <= int(d) <= 6})
    try:
        day_of_month = int(source.get('day_of_month') or 1)
    except (TypeError, ValueError):
        day_of_month = 1
    day_of_month = min(31, max(1, day_of_month))
    return {
        'freq': freq,
        'interval': interval,
        'time': str(source.get('time') or '09:00'),
        'days': days,
        'day_of_month': day_of_month,
    }


def _parse_hhmm(value: str):
    try:
        hours, minutes = str(value or '09:00').split(':')[:2]
        return int(hours), int(minutes)
    except Exception:
        return 9, 0


def is_schedule_due(schedule: Optional[Dict[str, Any]], now: datetime,
                    last_sent: Optional[datetime]) -> bool:
    """Проверяет, пора ли отправить периодическую сводку."""
    sched = normalize_schedule(schedule)
    freq = sched['freq']
    interval = sched['interval']

    if freq == 'minutes':
        if last_sent is None:
            return False
        return (now - last_sent).total_seconds() >= interval * 60
    if freq == 'hours':
        if last_sent is None:
            return False
        return (now - last_sent).total_seconds() >= interval * 3600

    hours, minutes = _parse_hhmm(sched['time'])
    if (now.hour, now.minute) < (hours, minutes):
        return False
    same_day_sent = bool(last_sent and last_sent.date() == now.date())
    if freq == 'daily':
        return not same_day_sent
    if freq == 'weekly':
        if now.weekday() not in sched['days']:
            return False
        return not same_day_sent
    if freq == 'monthly':
        if now.day != sched['day_of_month']:
            return False
        return not same_day_sent
    return False


def describe_schedule(schedule: Optional[Dict[str, Any]]) -> str:
    """Человекочитаемое описание периодической отправки."""
    sched = normalize_schedule(schedule)
    freq = sched['freq']
    if freq == 'minutes':
        return f"Каждые {sched['interval']} мин."
    if freq == 'hours':
        return f"Каждые {sched['interval']} ч."
    if freq == 'daily':
        return f"Ежедневно в {sched['time']}"
    if freq == 'weekly':
        days = ', '.join(WEEKDAY_NAMES[d] for d in sched['days']) or '—'
        return f"Еженедельно ({days}) в {sched['time']}"
    if freq == 'monthly':
        return f"Ежемесячно {sched['day_of_month']}-го числа в {sched['time']}"
    return '—'


class NotifyOperations:
    def __init__(self, main_window):
        self.app = main_window
        self.timer = None
        self._schedule_last_sent = None
        self._started_at = None
        self._notified_error_keys = set()
        self._seen_refresh: Dict[str, str] = {}
        self._refresh_snapshot_ready = False

    # ---------- Таймер периодической отправки ----------

    def start_timer(self):
        if self.timer is None:
            self.timer = QTimer()
            self.timer.timeout.connect(self._tick)
            self.timer.start(30000)
        self._schedule_last_sent = datetime.now()
        self._tick()

    def apply_settings(self):
        """Вызывается после сохранения настроек."""
        self._schedule_last_sent = datetime.now()
        self._tick()

    def _tick(self):
        settings = SettingsManager()
        notify = settings.section('notify')
        schedule_enabled = notify.get('schedule_enabled', notify.get('auto_enabled', False))
        if not schedule_enabled:
            return
        schedule = notify.get('schedule')
        if not isinstance(schedule, dict):
            schedule = {'freq': 'daily', 'time': notify.get('daily_time', '09:00')}
        now = datetime.now()
        if self._schedule_last_sent is None:
            self._schedule_last_sent = now
        if is_schedule_due(schedule, now, self._schedule_last_sent):
            self._schedule_last_sent = now
            self.send_summary_now()

    # ---------- Отправка ----------

    def send_summary_now(self, channels=None):
        results = send_summary(self.app, channels=channels)
        return results

    def send_telegram_test(self, token, chat_id):
        return send_telegram(token, chat_id, "Тестовое сообщение от PowerBIManager")

    def send_email_test(self, config):
        subject = f"{config.get('subject_prefix', '[Power BI Monitor]')} Тестовое письмо"
        body = "Это тестовое письмо от приложения PowerBIManager."
        return send_email(config, subject, body, body)

    # ---------- Триггеры ----------

    def on_monitoring_stopped(self):
        settings = SettingsManager()
        notify = settings.section('notify')
        if notify.get('send_on_finish_monitoring'):
            self.send_summary_now()

    def check_errors(self, items):
        """Проверяет события: новые сбои и завершённые обновления."""
        settings = SettingsManager()
        notify = settings.section('notify')
        self._check_error_events(items, settings, notify)
        self._check_success_events(items, settings, notify)

    def _check_error_events(self, items, settings, notify):
        """Отправляет короткое уведомление о новых ошибках (без повторов)."""
        if not notify.get('send_on_errors'):
            return
        mode = 'server' if getattr(self.app, 'current_mode', '') == 'server' else 'service'
        details = collect_failed_details(items, mode)
        if not details:
            return
        new_details = [
            d for d in details if d.get('name') not in self._notified_error_keys
        ]
        if not new_details:
            return
        self._notified_error_keys.update(d.get('name') for d in new_details)
        plain = build_error_notification(items, mode, html_mode=False, details=new_details)
        html_text = build_error_notification(items, mode, html_mode=True, details=new_details)
        log = getattr(self.app, 'log_message', None)
        send_event_message(settings, 'Ошибки обновления', plain, html_text, log=log)

    def _check_success_events(self, items, settings, notify):
        """Отправляет уведомление при завершении обновления объектов."""
        if not notify.get('send_on_refresh'):
            return
        mode = 'server' if getattr(self.app, 'current_mode', '') == 'server' else 'service'
        statuses = collect_status_details(items, mode)
        current: Dict[str, str] = {}
        for detail in statuses:
            if not is_success_status(detail.get('status', '')):
                continue
            current[str(detail.get('name', ''))] = str(detail.get('last_run', ''))

        if not self._refresh_snapshot_ready:
            # Первый снимок — только запоминаем состояние, без отправки.
            self._seen_refresh = current
            self._refresh_snapshot_ready = True
            return

        changed = [
            detail for detail in statuses
            if is_success_status(detail.get('status', ''))
            and current.get(str(detail.get('name', '')))
            != self._seen_refresh.get(str(detail.get('name', '')))
        ]
        self._seen_refresh = current
        if not changed:
            return
        plain = build_success_notification(changed, html_mode=False)
        html_text = build_success_notification(changed, html_mode=True)
        log = getattr(self.app, 'log_message', None)
        send_event_message(settings, 'Обновление завершено', plain, html_text, log=log)
