#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Пути данных приложения: настройки, логи, локальная история обновлений.
По умолчанию папка %APPDATA%/PowerBIManager. Другую папку можно задать
в настройках; выбор хранится в файле location.json в папке по умолчанию.
"""

import json
import logging
import os
import shutil
import sys

logger = logging.getLogger(__name__)

APP_DIR_NAME = 'PowerBIManager'
LEGACY_APP_DIR_NAMES = ('PowerBIDatasetManager',)
LOCATION_FILE = 'location.json'
SETTINGS_FILE = 'settings.json'
# Файлы данных, которые переносятся в новую папку при её смене.
DATA_FILES = (SETTINGS_FILE, 'notify_history.json', 'refresh_history.sqlite3')
DATA_DIRS = ('logs',)


def is_frozen() -> bool:
    """True, если программа запущена как собранный .exe (PyInstaller)."""
    return bool(getattr(sys, 'frozen', False))


def default_data_dir() -> str:
    """Папка данных по умолчанию (%APPDATA%/PowerBIManager)."""
    base = os.environ.get('APPDATA')
    if not base:
        base = os.path.join(os.path.expanduser('~'), '.config')
    return os.path.join(base, APP_DIR_NAME)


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


def _location_file() -> str:
    return os.path.join(default_data_dir(), LOCATION_FILE)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def get_data_dir_setting() -> str:
    """Папка данных из настроек ('' — папка по умолчанию)."""
    try:
        with open(_location_file(), 'r', encoding='utf-8') as f:
            return str(json.load(f).get('data_dir') or '').strip()
    except (OSError, ValueError, AttributeError):
        return ''


def set_data_dir(path: str) -> None:
    """Задаёт папку данных. Пустой путь или папка по умолчанию — сброс."""
    base = default_data_dir()
    path = (path or '').strip()
    location = _location_file()
    if not path or _norm(path) == _norm(base):
        if os.path.isfile(location):
            os.remove(location)
        return
    os.makedirs(base, exist_ok=True)
    with open(location, 'w', encoding='utf-8') as f:
        json.dump({'data_dir': os.path.abspath(path)}, f, ensure_ascii=False, indent=2)


def app_data_dir() -> str:
    """Текущая папка данных: выбранная в настройках или по умолчанию."""
    base = default_data_dir()
    _migrate_legacy_dir(os.path.dirname(base), base)
    custom = get_data_dir_setting()
    if custom:
        return custom
    return base


def migrate_data(old_dir: str, new_dir: str) -> None:
    """Копирует настройки, журналы и историю в новую папку (существующие не трогает)."""
    if _norm(old_dir) == _norm(new_dir):
        return
    try:
        os.makedirs(new_dir, exist_ok=True)
        for name in DATA_FILES:
            src = os.path.join(old_dir, name)
            dst = os.path.join(new_dir, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                shutil.copy2(src, dst)
        for name in DATA_DIRS:
            src = os.path.join(old_dir, name)
            dst = os.path.join(new_dir, name)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
    except OSError as e:
        logger.warning("Не удалось перенести данные в %s: %s", new_dir, e)


def log_file_path() -> str:
    """Путь к файлу лога."""
    return os.path.join(app_data_dir(), 'logs', 'powerbi_monitor.log')


def history_db_path() -> str:
    """Путь к локальной базе результатов обновлений."""
    return os.path.join(app_data_dir(), 'refresh_history.sqlite3')
