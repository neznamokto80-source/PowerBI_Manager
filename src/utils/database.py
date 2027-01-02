# -*- coding: utf-8 -*-
"""Единая база SQLite: настройки, логи, журналы и история обновлений."""

import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
from datetime import datetime

from src.utils import sqlite_store, storage
from src.utils.log_mask import mask_text

logger = logging.getLogger(__name__)

DB_FILE = 'powerbimanager.db'
SETTINGS_KEY = 'main'
STORAGE_MODE_KEY = 'storage_mode'
LOG_FILE = 'powerbi_monitor.log'
NOTIFY_FILE = 'notify_history.json'
REFRESH_FILE = 'refresh_history.sqlite3'


def _bootstrap_conn():
    """Соединение с базовой базой для выбора хранилища (без миграций)."""
    from src.utils import app_paths
    return sqlite_store.connect(app_paths.default_db_path())


def get_storage_mode() -> str:
    """Выбранное хранилище: 'db' (по умолчанию) или 'file'."""
    return storage.raw_storage_mode()


def set_storage_mode(mode: str) -> str:
    """Меняет хранилище и переносит данные. Возвращает 'db' или 'file'."""
    return storage.set_mode(mode)


def _is_file_storage(path=None) -> bool:
    return path is None and get_storage_mode() == 'file'


def _data_files():
    from src.utils import app_paths
    base = app_paths.app_data_dir()
    return {
        'settings': os.path.join(base, 'settings.json'),
        'logs': os.path.join(base, 'logs', LOG_FILE),
        'notify': os.path.join(base, NOTIFY_FILE),
        'refresh': os.path.join(base, REFRESH_FILE),
    }


def _write_json_atomic(path: str, data) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='pbm_', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _parse_log_line(text: str):
    match = _LOG_LINE_RE.match(text)
    if not match:
        return None
    created, name, level, message = match.groups()
    return {
        'created_at': created,
        'logger': name,
        'level': level,
        'message': message,
    }

_migration_lock = threading.RLock()
_migrated_paths = set()
_migrating_paths = set()

_LOG_LINE_RE = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:,\d+)?\s+-\s+([^\s]+)\s+-\s+'
    r'(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+-\s+(.*)$'
)


def _data_dir():
    from src.utils import app_paths
    return app_paths.app_data_dir()


def database_path() -> str:
    """Путь к общей базе данных приложения."""
    return os.path.join(_data_dir(), DB_FILE)


def _format_now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _connect(path=None):
    path = os.path.abspath(path or database_path())
    conn = sqlite_store.connect(path)
    if path not in _migrated_paths and path not in _migrating_paths:
        with _migration_lock:
            if path not in _migrated_paths and path not in _migrating_paths:
                _migrating_paths.add(path)
                try:
                    _migrate_legacy(conn, os.path.dirname(path))
                    _migrated_paths.add(path)
                finally:
                    _migrating_paths.discard(path)
    return conn


def open_connection(path=None):
    """Открывает соединение с базой и выполняет миграцию старых файлов."""
    return _connect(path)


def migrate_directory(directory: str) -> None:
    """Переносит старые файлы папки данных в общую базу SQLite."""
    path = os.path.join(directory, DB_FILE)
    conn = _connect(path)
    try:
        conn.commit()
    finally:
        conn.close()


def _remove_file(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError as exc:
        logger.warning("Не удалось удалить старый файл %s: %s", path, exc)


def _has_settings(conn) -> bool:
    row = conn.execute(
        "SELECT 1 FROM settings WHERE key = ?", (SETTINGS_KEY,)
    ).fetchone()
    return row is not None


def _migrate_legacy(conn, directory: str) -> None:
    """Импортирует settings.json, notify_history.json, логи и старую БД."""
    now = _format_now()
    # Настройки
    legacy_settings = os.path.join(directory, 'settings.json')
    if os.path.isfile(legacy_settings) and not _has_settings(conn):
        try:
            with open(legacy_settings, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                conn.execute(
                    "INSERT OR REPLACE INTO settings(key, value, updated_at) "
                    "VALUES (?, ?, ?)",
                    (SETTINGS_KEY, json.dumps(data, ensure_ascii=False), now),
                )
                conn.commit()
                _remove_file(legacy_settings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось перенести настройки в БД: %s", exc)

    # Журнал отправок уведомлений
    legacy_notify = os.path.join(directory, 'notify_history.json')
    if os.path.isfile(legacy_notify):
        try:
            with open(legacy_notify, 'r', encoding='utf-8') as handle:
                entries = json.load(handle)
            if isinstance(entries, list):
                existing = conn.execute(
                    "SELECT COUNT(*) FROM notify_history"
                ).fetchone()[0]
                if not existing:
                    for entry in reversed(entries):
                        if not isinstance(entry, dict):
                            continue
                        conn.execute(
                            "INSERT INTO notify_history"
                            "(time, kind, channel, ok, status, subject) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (
                                str(entry.get('time', '')),
                                str(entry.get('kind', '')),
                                str(entry.get('channel', '')),
                                1 if entry.get('ok') else 0,
                                str(entry.get('status', '')),
                                str(entry.get('subject', '')),
                            ),
                        )
                    conn.commit()
                _remove_file(legacy_notify)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось перенести журнал отправок в БД: %s", exc)

    # Старая история обновлений (отдельный SQLite-файл)
    legacy_history = os.path.join(directory, 'refresh_history.sqlite3')
    if os.path.isfile(legacy_history):
        try:
            old = sqlite3.connect(legacy_history)
            try:
                rows = old.execute(
                    "SELECT finished_at, mode, name, status, duration_sec, "
                    "error_reason FROM refresh_results ORDER BY id"
                ).fetchall()
            except sqlite3.Error:
                rows = []
            finally:
                old.close()
            if rows:
                conn.executemany(
                    "INSERT INTO refresh_results"
                    "(finished_at, mode, name, status, duration_sec, error_reason) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    rows,
                )
                conn.commit()
            for suffix in ('', '-wal', '-shm'):
                _remove_file(legacy_history + suffix)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось перенести историю обновлений в БД: %s", exc)

    # Текстовый лог
    legacy_log = os.path.join(directory, 'logs', 'powerbi_monitor.log')
    if os.path.isfile(legacy_log):
        try:
            inserted = 0
            with open(legacy_log, 'r', encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    text = line.rstrip('\n')
                    if not text:
                        continue
                    match = _LOG_LINE_RE.match(text)
                    if match:
                        created, name, level, message = match.groups()
                    else:
                        created, name, level, message = (
                            now, 'legacy', 'INFO', text
                        )
                    conn.execute(
                        "INSERT INTO logs(created_at, level, logger, message) "
                        "VALUES (?, ?, ?, ?)",
                        (created, level, name, mask_text(message)),
                    )
                    inserted += 1
            conn.commit()
            if inserted:
                _remove_file(legacy_log)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось перенести текстовый лог в БД: %s", exc)


# ---------- Настройки ----------

def load_settings_data(path=None):
    """Возвращает сохранённый словарь настроек или None."""
    return storage.get_settings_store(path=path).load()


def save_settings_data(data: dict, path=None) -> bool:
    """Сохраняет словарь настроек в выбранное хранилище."""
    return storage.get_settings_store(path=path).save(data)


# ---------- Логи ----------

_log_counter = 0
_log_lock = threading.Lock()
MAX_LOG_ROWS = 5000


def add_log(level: str, logger_name: str, message: str,
            created_at: str = '', path=None) -> None:
    """Добавляет строку лога через выбранное хранилище."""
    storage.get_log_store(path=path).add(level, logger_name, message, created_at)


def _row_to_log(row) -> dict:
    return {
        'created_at': row['created_at'],
        'level': row['level'],
        'logger': row['logger'],
        'message': row['message'],
    }


def recent_logs(limit: int = 500, path=None):
    """Возвращает последние записи лога в хронологическом порядке."""
    return storage.get_log_store(path=path).recent(limit)


def clear_logs(path=None) -> None:
    """Удаляет все записи логов."""
    storage.get_log_store(path=path).clear()


# ---------- Журнал отправок уведомлений ----------

def load_notify_history(path=None):
    return storage.get_notify_store(path=path).load()


def add_notify_entry(entry: dict, max_entries: int = 200, path=None) -> None:
    storage.get_notify_store(path=path).add(entry, max_entries)


def load_app_state(key: str, path=None):
    """Читает служебное состояние из таблицы app_state."""
    conn = None
    try:
        conn = _connect(path)
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = ?", (str(key),)
        ).fetchone()
        if row is None:
            return None
        return json.loads(row['value'])
    except Exception:  # noqa: BLE001
        return None
    finally:
        if conn is not None:
            conn.close()


def save_app_state(key: str, value, path=None) -> bool:
    """Сохраняет служебное состояние в таблицу app_state."""
    conn = None
    try:
        conn = _connect(path)
        conn.execute(
            "INSERT INTO app_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(key), json.dumps(value, ensure_ascii=False)),
        )
        conn.commit()
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        if conn is not None:
            conn.close()


def clear_notify_history(path=None) -> None:
    storage.get_notify_store(path=path).clear()
