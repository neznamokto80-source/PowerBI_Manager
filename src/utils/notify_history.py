#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал отправок уведомлений: когда, в какой канал и с каким статусом.
Хранится в таблице notify_history общей базы SQLite приложения.
"""

from datetime import datetime
from typing import Any, Dict, List

from src.utils import database

MAX_ENTRIES = 200
MAX_STATUS_LEN = 400


def history_path() -> str:
    """Путь к базе данных журнала (для тестов и диагностики)."""
    return database.database_path()


def load_history() -> List[Dict[str, Any]]:
    """Возвращает записи журнала, новые сверху."""
    return database.load_notify_history(path=history_path())


def add_entry(kind: str, channel: str, ok: bool, status: str,
              subject: str = '') -> None:
    """Добавляет запись об отправке. Ошибки записи не влияют на отправку."""
    status_text = str(status or '').strip()
    if len(status_text) > MAX_STATUS_LEN:
        status_text = status_text[:MAX_STATUS_LEN] + '...'
    entry = {
        'time': datetime.now().strftime('%d.%m.%Y %H:%M:%S'),
        'kind': str(kind or ''),
        'channel': str(channel or ''),
        'ok': bool(ok),
        'status': status_text,
        'subject': str(subject or ''),
    }
    database.add_notify_entry(entry, max_entries=MAX_ENTRIES,
                              path=history_path())


def clear_history() -> None:
    """Очищает журнал отправок."""
    database.clear_notify_history(path=history_path())
