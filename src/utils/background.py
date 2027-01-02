#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Запуск долгих задач в фоновом потоке без блокировки окна.

Результат, ошибка и прогресс передаются в главный поток через сигналы Qt.
Для отмены используется CancelToken.
"""

import logging

from PyQt5.QtCore import QThread, Qt, pyqtSignal

logger = logging.getLogger(__name__)


class TaskCancelled(Exception):
    """Операцию отменил пользователь."""


class CancelToken:
    """Флаг отмены для фоновой задачи."""

    def __init__(self):
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def raise_if_cancelled(self):
        if self._cancelled:
            raise TaskCancelled()


class BackgroundWorker(QThread):
    """Поток для одной функции: результат, ошибка, отмена или прогресс."""

    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()
    progress = pyqtSignal(int, str)

    def __init__(self, fn, parent=None, token=None, pass_context=False):
        super().__init__(parent)
        self._fn = fn
        self._pass_context = pass_context
        self.token = token if token is not None else CancelToken()

    def report(self, percent: int, text: str = ''):
        """Сообщает о ходе работы (сигнал доходит до главного потока)."""
        self.progress.emit(int(percent), str(text))

    def run(self):
        try:
            if self._pass_context:
                result = self._fn(self.token, self.report)
            else:
                result = self._fn()
        except TaskCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка фоновой задачи")
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(result)


def run_in_background(parent, fn, on_success=None, on_error=None,
                      on_progress=None, cancellable=False, on_cancelled=None,
                      token=None):
    """Запускает fn в отдельном потоке.

    Без cancellable: fn().
    С cancellable: fn(token, report), где token — CancelToken,
    report(percent, text) — сообщение о прогрессе.

    on_success(result), on_error(text), on_progress(percent, text) и
    on_cancelled() вызываются в главном потоке.
    Поток удаляется после завершения. Ссылка хранится в parent._background_workers.
    """
    worker = BackgroundWorker(fn, parent, token=token, pass_context=cancellable)
    if on_success is not None:
        worker.succeeded.connect(on_success, Qt.QueuedConnection)
    if on_error is not None:
        worker.failed.connect(on_error, Qt.QueuedConnection)
    if on_progress is not None:
        worker.progress.connect(on_progress, Qt.QueuedConnection)
    if on_cancelled is not None:
        worker.cancelled.connect(on_cancelled, Qt.QueuedConnection)

    workers = getattr(parent, '_background_workers', None)
    if workers is None:
        workers = []
        setattr(parent, '_background_workers', workers)
    workers.append(worker)

    def _cleanup():
        if worker in workers:
            workers.remove(worker)

    worker.finished.connect(_cleanup, Qt.QueuedConnection)
    worker.finished.connect(worker.deleteLater)
    worker.start()
    return worker
