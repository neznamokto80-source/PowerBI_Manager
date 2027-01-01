#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Журнал отправок уведомлений: когда, в какой канал и с каким статусом.
Хранится в JSON-файле в профиле пользователя рядом с настройками:
(%APPDATA%/PowerBIManager/notify_history.json на Windows).
"""

import json
import logging
import os
import tempfile
from datetime import datetime
from typing import Any, Dict, List

from src.core.settings_manager import SettingsManager

logger = logging.getLogger(__name__)

MAX_ENTRIES = 200
MAX_STATUS_LEN = 400


def history_path() -> str:
    return os.path.join(SettingsManager.get_settings_dir(), 'notify_history.json')


def load_history() -> List[Dict[str, Any]]:
    """Возвращает записи журнала, новые сверху."""
    path = history_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, list):
            return [entry for entry in data if isinstance(entry, dict)]
    except Exception as e:
        logger.warning("Не удалось прочитать историю рассылок %s: %s", path, e)
    return []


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
    try:
        entries = load_history()
        entries.insert(0, entry)
        entries = entries[:MAX_ENTRIES]
        path = history_path()
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=directory, suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception as e:
        logger.warning("Не удалось записать историю рассылок: %s", e)


def clear_history() -> None:
    """Очищает журнал отправок."""
    try:
        path = history_path()
        if os.path.isfile(path):
            os.remove(path)
    except Exception as e:
        logger.warning("Не удалось очистить историю рассылок: %s", e)
