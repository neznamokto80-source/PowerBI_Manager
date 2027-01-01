#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Управление рассылками: ручная отправка, периодическая отправка по расписанию,
уведомления по событиям (сбой обновления, завершение обновления, остановка
мониторинга).
"""

import logging
from datetime import datetime, timedelta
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
# Пауза перед повтором рассылки, если отправка не удалась (обрыв сети и т.п.)
SCHEDULE_RETRY_MINUTES = 5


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
                    last_sent: Optional[datetime],
                    started_at: Optional[datetime] = None) -> bool:
    """Проверяет, пора ли отправить периодическую сводку.

    last_sent — время реальной отправки (None, если ещё не отправляли).
    started_at — когда включили расписание: от него считаются интервалы
    «каждые N минут/часов», чтобы не слать сразу после запуска.
    """
    sched = normalize_schedule(schedule)
    freq = sched['freq']
    interval = sched['interval']

    if freq in ('minutes', 'hours'):
        base = last_sent or started_at
        if base is None:
            return False
        period = interval * 60 if freq == 'minutes' else interval * 3600
        return (now - base).total_seconds() >= period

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


def _failure_stamp(detail: Dict[str, Any]) -> str:
    """Время сбоя: по нему отличаем новый сбой от того же самого."""
    return str(detail.get('raw_time') or detail.get('last_run') or '')


def _schedule_from_notify(notify: Dict[str, Any]) -> Dict[str, Any]:
    schedule = notify.get('schedule')
    if not isinstance(schedule, dict):
        schedule = {'freq': 'daily', 'time': notify.get('daily_time', '09:00')}
    return schedule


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
        self._schedule_retry_at = None
        self._schedule_key = None
        self._started_at = None
        self._notified_error_keys: Dict[str, str] = {}
        self._error_snapshot_ready = False
        self._seen_refresh: Dict[str, str] = {}
        self._refresh_snapshot_ready = False

    # ---------- Таймер периодической отправки ----------

    def start_timer(self):
        if self.timer is None:
            self.timer = QTimer()
            self.timer.timeout.connect(self._tick)
            self.timer.start(30000)
        # Время отправки не подставляем: иначе ежедневная рассылка считалась бы
        # уже отправленной сегодня и не сработала бы в день запуска программы.
        self._started_at = datetime.now()
        self._tick()

    def apply_settings(self):
        """Вызывается после сохранения настроек."""
        schedule = _schedule_from_notify(SettingsManager().section('notify'))
        key = tuple(sorted(normalize_schedule(schedule).items()))
        if self._schedule_key is not None and key != self._schedule_key:
            # Расписание изменили: считаем, что сегодня ещё не отправляли,
            # иначе новая настройка не сработает в тот же день.
            self._schedule_last_sent = None
            self._schedule_retry_at = None
        self._schedule_key = key
        self._started_at = datetime.now()
        self._tick()

    def _tick(self):
        try:
            settings = SettingsManager()
            notify = settings.section('notify')
            schedule_enabled = notify.get('schedule_enabled', notify.get('auto_enabled', False))
            if not schedule_enabled:
                return
            schedule = _schedule_from_notify(notify)
            now = datetime.now()
            if self._schedule_retry_at is not None and now < self._schedule_retry_at:
                return
            if is_schedule_due(schedule, now, self._schedule_last_sent, self._started_at):
                results = self.send_summary_now(kind='По расписанию')
                ok = any(sent for sent, _msg in (results or {}).values())
                if ok:
                    self._schedule_last_sent = now
                    self._schedule_retry_at = None
                else:
                    # Отправка не удалась: не считаем сводку отправленной,
                    # повторим попытку через несколько минут.
                    self._schedule_retry_at = now + timedelta(minutes=SCHEDULE_RETRY_MINUTES)
                    logger.warning(
                        "Рассылка по расписанию не отправлена, повтор через %s мин.",
                        SCHEDULE_RETRY_MINUTES,
                    )
        except Exception as exc:  # noqa: BLE001 - таймер не должен падать молча
            logger.exception("Ошибка периодической рассылки: %s", exc)

    # ---------- Отправка ----------

    def send_summary_now(self, channels=None, kind: str = 'Ручная отправка'):
        results = send_summary(self.app, channels=channels, kind=kind)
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
            self.send_summary_now(kind='Остановка мониторинга')

    def check_errors(self, items):
        """Проверяет события: новые сбои и завершённые обновления."""
        settings = SettingsManager()
        notify = settings.section('notify')
        self._check_error_events(items, settings, notify)
        self._check_success_events(items, settings, notify)

    def _check_error_events(self, items, settings, notify):
        """Отправляет короткое уведомление о новых ошибках (без повторов)."""
        mode = 'server' if getattr(self.app, 'current_mode', '') == 'server' else 'service'
        details = collect_failed_details(items, mode)
        stamps = {str(d.get('name')): _failure_stamp(d) for d in details}
        if not self._error_snapshot_ready:
            # Первый снимок после запуска: только запоминаем сбои, без отправки.
            self._notified_error_keys = dict(stamps)
            self._error_snapshot_ready = True
            return
        if not notify.get('send_on_errors'):
            # События выключены: запоминаем состояние, но ничего не шлём.
            self._notified_error_keys = dict(stamps)
            return
        # Сбой исчез или обновился — забываем старую отметку.
        self._notified_error_keys = {
            name: seen for name, seen in self._notified_error_keys.items()
            if stamps.get(name) == seen
        }
        # Новый сбой — новая запись (датасет не был в ошибке или ошибка новая).
        new_details = [
            d for d in details
            if self._notified_error_keys.get(str(d.get('name'))) != _failure_stamp(d)
        ]
        if not new_details:
            return
        plain = build_error_notification(items, mode, html_mode=False, details=new_details)
        html_text = build_error_notification(items, mode, html_mode=True, details=new_details)
        log = getattr(self.app, 'log_message', None)
        results = send_event_message(settings, 'Ошибки обновления', plain, html_text, log=log)
        # Отметку ставим только после успешной отправки, иначе при обрыве сети
        # или временно выключенном канале уведомление потерялось бы навсегда.
        if any(ok for ok, _msg in (results or {}).values()):
            for detail in new_details:
                self._notified_error_keys[str(detail.get('name'))] = _failure_stamp(detail)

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
            # Сырое время точнее отформатированного: две быстрые перезагрузки
            # в одну минуту не потеряются.
            stamp = str(detail.get('raw_time') or detail.get('last_run', ''))
            current[str(detail.get('name', ''))] = stamp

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
