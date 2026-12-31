#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Управление рассылками: ручная отправка, ежедневный таймер,
уведомления при ошибках и при остановке мониторинга.
"""

import logging
from datetime import datetime

from PyQt5.QtCore import QTimer

from src.core.settings_manager import SettingsManager
from src.utils.notifier import (
    build_error_notification, collect_failed_details, send_email, send_summary,
    send_telegram,
)

logger = logging.getLogger(__name__)


class NotifyOperations:
    def __init__(self, main_window):
        self.app = main_window
        self.timer = None
        self._last_daily_date = None
        self._notified_error_keys = set()

    # ---------- Таймер ежедневной сводки ----------

    def start_timer(self):
        if self.timer is None:
            self.timer = QTimer()
            self.timer.timeout.connect(self._tick)
            self.timer.start(60000)
        self._tick()

    def apply_settings(self):
        """Вызывается после сохранения настроек."""
        self._tick()

    def _tick(self):
        settings = SettingsManager()
        notify = settings.section('notify')
        if not notify.get('auto_enabled'):
            return
        daily_time = (notify.get('daily_time') or '09:00').strip()
        now = datetime.now()
        today = now.date()
        if now.strftime('%H:%M') == daily_time and self._last_daily_date != today:
            self._last_daily_date = today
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
        """Отправляет короткое уведомление о новых ошибках (без повторов)."""
        settings = SettingsManager()
        notify = settings.section('notify')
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
        tg = settings.section('telegram')
        em = settings.section('email')
        if tg.get('enabled') and tg.get('bot_token') and tg.get('chat_id'):
            send_telegram(
                tg.get('bot_token'), tg.get('chat_id'), html_text,
                tg.get('parse_mode', 'HTML'),
            )
        if em.get('enabled') and em.get('smtp_host') and em.get('to'):
            send_email(
                em,
                f"{em.get('subject_prefix', '[Power BI Monitor]')} Ошибки обновления",
                plain,
                html_text.replace('\n', '<br>'),
            )
