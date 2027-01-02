#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Пути данных приложения: папка данных и общая база SQLite.
По умолчанию папка %APPDATA%/PowerBIManager. Другую папку можно задать
в настройках; выбор хранится в таблице app_state базовой базы SQLite.
"""

import json
import logging
import os
import shutil
import sys

from src.utils import sqlite_store

logger = logging.getLogger(__name__)

APP_DIR_NAME = 'PowerBIManager'
LEGACY_APP_DIR_NAMES = ('PowerBIDatasetManager',)
DB_FILE = 'powerbimanager.db'
LEGACY_LOCATION_FILE = 'location.json'
# Старые файлы данных: переносятся в SQLite при первом открытии базы.
DATA_FILES = (DB_FILE,)
DATA_DIRS = ()
_DATA_DIR_KEY = 'data_dir'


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


def default_db_path() -> str:
    """Путь к базовой базе данных в папке по умолчанию."""
    return os.path.join(default_data_dir(), DB_FILE)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _state_conn():
    return sqlite_store.connect(default_db_path())


def get_data_dir_setting() -> str:
    """Папка данных из настроек ('' — папка по умолчанию)."""
    legacy = os.path.join(default_data_dir(), LEGACY_LOCATION_FILE)
    if os.path.isfile(legacy):
        try:
            with open(legacy, 'r', encoding='utf-8') as handle:
                value = str(json.load(handle).get('data_dir') or '').strip()
            if value:
                set_data_dir(value)
            _remove_legacy_location(legacy)
        except (OSError, ValueError, AttributeError):
            pass
    conn = None
    try:
        conn = _state_conn()
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = ?", (_DATA_DIR_KEY,)
        ).fetchone()
        return str(row['value'] or '').strip() if row is not None else ''
    except Exception:  # noqa: BLE001
        return ''
    finally:
        if conn is not None:
            conn.close()


def _remove_legacy_location(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def set_data_dir(path: str) -> None:
    """Задаёт папку данных. Пустой путь или папка по умолчанию — сброс."""
    base = default_data_dir()
    path = (path or '').strip()
    conn = None
    try:
        conn = _state_conn()
        if not path or _norm(path) == _norm(base):
            conn.execute("DELETE FROM app_state WHERE key = ?", (_DATA_DIR_KEY,))
            _remove_legacy_location(
                os.path.join(default_data_dir(), LEGACY_LOCATION_FILE)
            )
        else:
            conn.execute(
                "INSERT INTO app_state(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_DATA_DIR_KEY, os.path.abspath(path)),
            )
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def app_data_dir() -> str:
    """Текущая папка данных: выбранная в настройках или по умолчанию."""
    base = default_data_dir()
    _migrate_legacy_dir(os.path.dirname(base), base)
    custom = get_data_dir_setting()
    if custom:
        return custom
    return base


def migrate_data(old_dir: str, new_dir: str) -> None:
    """Переносит базу данных в новую папку (существующую не трогает)."""
    if _norm(old_dir) == _norm(new_dir):
        return
    try:
        os.makedirs(new_dir, exist_ok=True)
        # Сначала переносим старые файлы в общую базу исходной папки.
        try:
            from src.utils import database
            database.migrate_directory(old_dir)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось подготовить базу к переносу: %s", exc)
        src = os.path.join(old_dir, DB_FILE)
        dst = os.path.join(new_dir, DB_FILE)
        if os.path.isfile(src) and not os.path.exists(dst):
            import sqlite3
            source_conn = sqlite3.connect(src)
            try:
                target_conn = sqlite3.connect(dst)
                try:
                    source_conn.backup(target_conn)
                finally:
                    target_conn.close()
            finally:
                source_conn.close()
    except OSError as exc:
        logger.warning("Не удалось перенести данные в %s: %s", new_dir, exc)


def database_path() -> str:
    """Путь к общей базе данных SQLite в текущей папке данных."""
    return os.path.join(app_data_dir(), DB_FILE)


def history_db_path() -> str:
    """Устаревшее имя: история обновлений теперь в общей базе."""
    return database_path()


def log_file_path() -> str:
    """Устаревшее имя: логи теперь хранятся в общей базе SQLite."""
    return database_path()
