#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Пути данных приложения: настройки, логи, локальная история обновлений.
"""

import os
import sys

APP_DIR_NAME = 'PowerBIManager'
LEGACY_APP_DIR_NAMES = ('PowerBIDatasetManager',)


def is_frozen() -> bool:
    """True, если программа запущена как собранный .exe (PyInstaller)."""
    return bool(getattr(sys, 'frozen', False))


def _migrate_legacy_dir(base: str, target: str) -> None:
    """Переносит данные из старой папки приложения в новую (один раз)."""
    if os.path.exists(target):
        return
    for legacy in LEGACY_APP_DIR_NAMES:
        old_dir = os.path.join(base, legacy)
        if os.path.isdir(old_dir):
            try:
                os.rename(old_dir, target)
            except OSError:
                pass
            return


def app_data_dir() -> str:
    """Каталог данных пользователя (%APPDATA%/PowerBIManager)."""
    base = os.environ.get('APPDATA')
    if not base:
        base = os.path.join(os.path.expanduser('~'), '.config')
    target = os.path.join(base, APP_DIR_NAME)
    _migrate_legacy_dir(base, target)
    return target


def log_file_path() -> str:
    """Путь к файлу лога."""
    return os.path.join(app_data_dir(), 'logs', 'powerbi_monitor.log')


def history_db_path() -> str:
    """Путь к локальной базе результатов обновлений."""
    return os.path.join(app_data_dir(), 'refresh_history.sqlite3')
