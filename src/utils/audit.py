# -*- coding: utf-8 -*-
"""Единый журнал операций с сервером PBIRS: кто, что, когда, результат."""

import getpass
from datetime import datetime

from src.utils import database

AUDIT_KEY = 'server_audit_log'
MAX_AUDIT_ENTRIES = 2000


def current_user() -> str:
    try:
        return getpass.getuser() or 'unknown'
    except Exception:  # noqa: BLE001
        return 'unknown'


def log_operation(action: str, target: str = '', result: str = 'ok',
                  details: str = '', user: str = '') -> dict:
    """Записывает операцию с сервером в общий журнал аудита."""
    entry = {
        'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'user': user or current_user(),
        'action': str(action or ''),
        'target': str(target or ''),
        'result': str(result or ''),
        'details': str(details or ''),
    }
    items = list_operations()
    items.insert(0, entry)
    database.save_app_state(AUDIT_KEY, items[:MAX_AUDIT_ENTRIES])
    return entry


def list_operations(limit: int = 500) -> list:
    data = database.load_app_state(AUDIT_KEY)
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)][:int(limit)]


def clear_operations() -> None:
    database.save_app_state(AUDIT_KEY, [])
