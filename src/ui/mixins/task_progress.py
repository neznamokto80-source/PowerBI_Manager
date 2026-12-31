#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Панель хода работы в верхней панели: фоновая задача и наблюдение
за обновлением. Показывает прошедшее время и кнопку «Отменить».
"""

import time

from PyQt5.QtCore import QTimer

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication


class TaskProgressMixin:
    """Показ хода фоновой задачи и наблюдения за обновлением."""

    def _init_task_progress(self):
        self._task_text = ''
        self._task_started_at = None
        self._task_token = None
        self._task_timer = QTimer(self)
        self._task_timer.setInterval(1000)
        self._task_timer.timeout.connect(self._refresh_activity)

    @staticmethod
    def _format_elapsed(seconds) -> str:
        total = max(0, int(seconds))
        return f"{total // 60:02d}:{total % 60:02d}"

    def _activity_parts(self):
        """Строки хода работы: фоновая задача и наблюдение за обновлением."""
        parts = []
        if self._task_started_at is not None:
            elapsed = time.monotonic() - self._task_started_at
            text = self._task_text or 'Выполняется операция'
            parts.append(f"{text} · прошло {self._format_elapsed(elapsed)}")
        items = getattr(self, '_refresh_watch_items', None) or []
        if items:
            done = len(getattr(self, '_refresh_watch_completed', []) or [])
            total = done + len(items)
            started = getattr(self, '_refresh_watch_started_at', None)
            elapsed = time.monotonic() - started if started is not None else 0
            parts.append(
                f"Обновление: {done} из {total} · прошло {self._format_elapsed(elapsed)}"
            )
        return parts

    def _refresh_activity(self):
        """Обновляет надпись хода работы и видимость кнопки отмены."""
        label = getattr(self, 'task_progress_label', None)
        button = getattr(self, 'task_cancel_btn', None)
        parts = self._activity_parts()
        if parts:
            if label is not None:
                label.setText("   ".join(parts))
                label.setVisible(True)
            if button is not None:
                button.setVisible(True)
            if not self._task_timer.isActive():
                self._task_timer.start()
        else:
            if label is not None:
                label.setText('')
                label.setVisible(False)
            if button is not None:
                button.setVisible(False)
            if self._task_timer.isActive():
                self._task_timer.stop()

    def set_busy(self, busy: bool):
        """Блокирует кнопки на время операции и включает курсор ожидания."""
        self._busy = bool(busy)
        for btn in getattr(self, 'action_buttons', []) or []:
            if btn is not None:
                btn.setEnabled(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            if hasattr(self, 'status_bar'):
                self.status_bar.showMessage("Выполняется операция...")
        else:
            while QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

    def start_task_progress(self, text: str, token=None):
        """Показывает начало фоновой задачи с прошедшим временем."""
        self._task_text = text or 'Выполняется операция'
        self._task_started_at = time.monotonic()
        self._task_token = token
        self._refresh_activity()

    def update_task_progress(self, text: str = ''):
        """Меняет текст хода фоновой задачи."""
        if text:
            self._task_text = text
        self._refresh_activity()

    def stop_task_progress(self):
        """Скрывает ход фоновой задачи."""
        self._task_text = ''
        self._task_started_at = None
        self._task_token = None
        self._refresh_activity()

    def cancel_current_task(self):
        """Отменяет фоновую задачу или наблюдение за обновлением."""
        token = getattr(self, '_task_token', None)
        if token is not None and not token.is_cancelled():
            token.cancel()
            if hasattr(self, 'log_message'):
                self.log_message("Отмена операции...")
            return
        if getattr(self, '_refresh_watch_items', None):
            self.cancel_refresh_watch()
            if hasattr(self, 'log_message'):
                self.log_message("Наблюдение за обновлением остановлено")
            if hasattr(self, 'show_toast'):
                self.show_toast("Наблюдение остановлено", "info")
