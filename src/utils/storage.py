# -*- coding: utf-8 -*-
"""Единые интерфейсы хранилищ: настройки, логи, журналы и история обновлений.

Два варианта хранения: SQLite-база (режим 'db') и файлы в папке данных
(режим 'file'). Выбор режима хранится в app_state базовой базы.
Код приложения работает с интерфейсами SettingsStore, LogStore, HistoryStore
и NotifyStore, а не с проверками режима.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime

from src.utils import app_paths, sqlite_store
from src.utils.log_mask import mask_text

logger = logging.getLogger(__name__)

DB_FILE = 'powerbimanager.db'
SETTINGS_KEY = 'main'
STORAGE_MODE_KEY = 'storage_mode'
LOG_FILE = 'powerbi_monitor.log'
NOTIFY_FILE = 'notify_history.json'
REFRESH_FILE = 'refresh_history.sqlite3'

DEFAULT_LOG_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_LOG_BACKUPS = 3
MAX_LOG_ROWS = 20000

_LOG_LINE_RE = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?:,\d+)?\s+-+\s+([^\s]+)\s+-+\s+'
    r'(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+-+\s+(.*)$'
)


def _now() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def data_files():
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


def _read_json(path, default=None):
    if not os.path.isfile(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось прочитать %s: %s", path, exc)
        return default


def _parse_log_line(text: str):
    match = _LOG_LINE_RE.match(text)
    if not match:
        return None
    created, name, level, message = match.groups()
    return {'created_at': created, 'logger': name, 'level': level, 'message': message}


# --------------------------------------------------------------------------- #
#  Интерфейсы
# --------------------------------------------------------------------------- #

class SettingsStore:
    """Хранилище словаря настроек."""

    def load(self):
        raise NotImplementedError

    def save(self, data: dict) -> bool:
        raise NotImplementedError


class LogStore:
    """Хранилище строк журнала."""

    def add(self, level, logger_name, message, created_at='') -> None:
        raise NotImplementedError

    def recent(self, limit: int = 500) -> list:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


class NotifyStore:
    """Хранилище журнала отправок уведомлений."""

    def load(self) -> list:
        raise NotImplementedError

    def add(self, entry: dict, max_entries: int = 200) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


class HistoryStore:
    """Хранилище истории обновлений."""

    def db_path(self) -> str:
        raise NotImplementedError

    def connect(self):
        raise NotImplementedError

    def rows(self) -> list:
        raise NotImplementedError

    def append_rows(self, rows) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError


# --------------------------------------------------------------------------- #
#  SQLite-хранилища
# --------------------------------------------------------------------------- #

class _DbMixin:
    def __init__(self, path=None):
        self._path = path

    def _conn(self):
        from src.utils import database
        return database.open_connection(self._path)


class DBSettingsStore(_DbMixin, SettingsStore):
    def load(self):
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)
            ).fetchone()
            if row is None:
                return None
            data = json.loads(row['value'])
            return data if isinstance(data, dict) else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось прочитать настройки из БД: %s", exc)
            return None
        finally:
            conn.close()

    def save(self, data: dict) -> bool:
        conn = None
        try:
            conn = self._conn()
            conn.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (SETTINGS_KEY, json.dumps(data, ensure_ascii=False), _now()),
            )
            conn.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            logger.error("Ошибка сохранения настроек в БД: %s", exc)
            return False
        finally:
            if conn is not None:
                conn.close()


class FileSettingsStore(SettingsStore):
    def load(self):
        data = _read_json(data_files()['settings'])
        return data if isinstance(data, dict) else None

    def save(self, data: dict) -> bool:
        try:
            _write_json_atomic(data_files()['settings'], data)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.error("Ошибка сохранения настроек в файл: %s", exc)
            return False


class DBLogStore(_DbMixin, LogStore):
    def __init__(self, path=None, max_rows: int = MAX_LOG_ROWS):
        super().__init__(path)
        self._max_rows = int(max_rows)

    def add(self, level, logger_name, message, created_at='') -> None:
        conn = None
        try:
            conn = self._conn()
            conn.execute(
                "INSERT INTO logs(created_at, level, logger, message) VALUES (?, ?, ?, ?)",
                (created_at or _now(), str(level), str(logger_name),
                 mask_text(str(message))),
            )
            conn.commit()
            conn.execute(
                "DELETE FROM logs WHERE id NOT IN "
                "(SELECT id FROM logs ORDER BY id DESC LIMIT ?)",
                (self._max_rows,),
            )
            conn.commit()
        except Exception:  # noqa: BLE001
            pass
        finally:
            if conn is not None:
                conn.close()

    def recent(self, limit: int = 500) -> list:
        conn = None
        try:
            conn = self._conn()
            rows = conn.execute(
                "SELECT created_at, level, logger, message FROM logs "
                "ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [
                {'created_at': r['created_at'], 'level': r['level'],
                 'logger': r['logger'], 'message': r['message']}
                for r in reversed(rows)
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось прочитать логи из БД: %s", exc)
            return []
        finally:
            if conn is not None:
                conn.close()

    def clear(self) -> None:
        conn = None
        try:
            conn = self._conn()
            conn.execute("DELETE FROM logs")
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось очистить логи в БД: %s", exc)
        finally:
            if conn is not None:
                conn.close()


class FileLogStore(LogStore):
    """Текстовый журнал с ограничением размера и ротацией .1, .2, ..."""

    def __init__(self, path=None, max_bytes: int = DEFAULT_LOG_MAX_BYTES,
                 backups: int = DEFAULT_LOG_BACKUPS):
        self.path = path or data_files()['logs']
        self.max_bytes = max(256, int(max_bytes))
        self.backups = max(0, int(backups))

    def _rotate(self) -> None:
        if self.backups <= 0:
            try:
                os.remove(self.path)
            except OSError:
                pass
            return
        for index in range(self.backups - 1, 0, -1):
            src = f"{self.path}.{index}"
            dst = f"{self.path}.{index + 1}"
            if os.path.isfile(src):
                try:
                    os.replace(src, dst)
                except OSError:
                    pass
        try:
            os.replace(self.path, self.path + '.1')
        except OSError:
            pass

    def add(self, level, logger_name, message, created_at='') -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            if os.path.isfile(self.path) and os.path.getsize(self.path) >= self.max_bytes:
                self._rotate()
            line = (
                f"{created_at or _now()} - {logger_name} - "
                f"{str(level)} - {mask_text(str(message))}\n"
            )
            with open(self.path, 'a', encoding='utf-8') as handle:
                handle.write(line)
        except Exception:  # noqa: BLE001
            pass

    def recent(self, limit: int = 500) -> list:
        rows = []
        try:
            if os.path.isfile(self.path):
                with open(self.path, 'r', encoding='utf-8', errors='replace') as handle:
                    for line in handle:
                        text = line.rstrip('\n')
                        if not text:
                            continue
                        parsed = _parse_log_line(text)
                        if parsed:
                            rows.append(parsed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось прочитать логи из файла: %s", exc)
            return []
        return rows[-int(limit):]

    def clear(self) -> None:
        for suffix in [''] + [f'.{i}' for i in range(1, self.backups + 1)]:
            try:
                if os.path.isfile(self.path + suffix):
                    os.remove(self.path + suffix)
            except OSError as exc:
                logger.warning("Не удалось очистить файл логов: %s", exc)


class DBNotifyStore(_DbMixin, NotifyStore):
    def load(self) -> list:
        conn = None
        try:
            conn = self._conn()
            rows = conn.execute(
                "SELECT time, kind, channel, ok, status, subject "
                "FROM notify_history ORDER BY id DESC LIMIT 200"
            ).fetchall()
            return [
                {'time': r['time'], 'kind': r['kind'], 'channel': r['channel'],
                 'ok': bool(r['ok']), 'status': r['status'], 'subject': r['subject']}
                for r in rows
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось прочитать историю рассылок из БД: %s", exc)
            return []
        finally:
            if conn is not None:
                conn.close()

    def add(self, entry: dict, max_entries: int = 200) -> None:
        conn = None
        try:
            conn = self._conn()
            conn.execute(
                "INSERT INTO notify_history(time, kind, channel, ok, status, subject) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (str(entry.get('time', '')), str(entry.get('kind', '')),
                 str(entry.get('channel', '')), 1 if entry.get('ok') else 0,
                 str(entry.get('status', '')), str(entry.get('subject', ''))),
            )
            conn.execute(
                "DELETE FROM notify_history WHERE id NOT IN "
                "(SELECT id FROM notify_history ORDER BY id DESC LIMIT ?)",
                (int(max_entries),),
            )
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось записать историю рассылок в БД: %s", exc)
        finally:
            if conn is not None:
                conn.close()

    def clear(self) -> None:
        conn = None
        try:
            conn = self._conn()
            conn.execute("DELETE FROM notify_history")
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось очистить историю рассылок в БД: %s", exc)
        finally:
            if conn is not None:
                conn.close()


class FileNotifyStore(NotifyStore):
    def load(self) -> list:
        data = _read_json(data_files()['notify'], [])
        return data if isinstance(data, list) else []

    def add(self, entry: dict, max_entries: int = 200) -> None:
        try:
            entries = self.load()
            entries.insert(0, dict(entry))
            _write_json_atomic(data_files()['notify'], entries[:int(max_entries)])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось записать журнал отправок в файл: %s", exc)

    def clear(self) -> None:
        try:
            path = data_files()['notify']
            if os.path.isfile(path):
                os.remove(path)
        except OSError as exc:
            logger.warning("Не удалось очистить журнал отправок: %s", exc)


_REFRESH_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS refresh_results ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "finished_at TEXT NOT NULL, mode TEXT NOT NULL, name TEXT NOT NULL,"
    "status TEXT NOT NULL, duration_sec REAL, error_reason TEXT)"
)


class DBHistoryStore(_DbMixin, HistoryStore):
    def db_path(self) -> str:
        return os.path.abspath(self._path or app_paths.database_path())

    def connect(self):
        return self._conn()

    def rows(self) -> list:
        conn = None
        try:
            conn = self._conn()
            return conn.execute(
                "SELECT finished_at, mode, name, status, duration_sec, error_reason "
                "FROM refresh_results ORDER BY id"
            ).fetchall()
        except Exception:  # noqa: BLE001
            return []
        finally:
            if conn is not None:
                conn.close()

    def append_rows(self, rows) -> None:
        conn = None
        try:
            conn = self._conn()
            conn.executemany(
                "INSERT INTO refresh_results"
                "(finished_at, mode, name, status, duration_sec, error_reason) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                list(rows),
            )
            conn.commit()
        finally:
            if conn is not None:
                conn.close()

    def clear(self) -> None:
        conn = None
        try:
            conn = self._conn()
            conn.execute("DELETE FROM refresh_results")
            conn.commit()
        finally:
            if conn is not None:
                conn.close()


class FileHistoryStore(HistoryStore):
    def __init__(self, path=None):
        self.path = path or data_files()['refresh']

    def db_path(self) -> str:
        return os.path.abspath(self.path)

    def connect(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute(_REFRESH_SCHEMA)
        conn.commit()
        return conn

    def rows(self) -> list:
        try:
            conn = self.connect()
            try:
                return conn.execute(
                    "SELECT finished_at, mode, name, status, duration_sec, error_reason "
                    "FROM refresh_results ORDER BY id"
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            return []

    def append_rows(self, rows) -> None:
        conn = self.connect()
        try:
            conn.executemany(
                "INSERT INTO refresh_results"
                "(finished_at, mode, name, status, duration_sec, error_reason) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                list(rows),
            )
            conn.commit()
        finally:
            conn.close()

    def clear(self) -> None:
        conn = self.connect()
        try:
            conn.execute("DELETE FROM refresh_results")
            conn.commit()
        finally:
            conn.close()


# --------------------------------------------------------------------------- #
#  Выбор режима и фабрики
# --------------------------------------------------------------------------- #

def _bootstrap_conn():
    return sqlite_store.connect(app_paths.default_db_path())


def raw_storage_mode() -> str:
    conn = None
    try:
        conn = _bootstrap_conn()
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = ?", (STORAGE_MODE_KEY,)
        ).fetchone()
        mode = str(row['value'] or '').strip().lower() if row is not None else 'db'
        return 'file' if mode == 'file' else 'db'
    except Exception:  # noqa: BLE001
        return 'db'
    finally:
        if conn is not None:
            conn.close()


def _save_raw_mode(mode: str) -> str:
    value = 'file' if str(mode or '').strip().lower() == 'file' else 'db'
    conn = None
    try:
        conn = _bootstrap_conn()
        conn.execute(
            "INSERT INTO app_state(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (STORAGE_MODE_KEY, value),
        )
        conn.commit()
    finally:
        if conn is not None:
            conn.close()
    return value


def get_stores(mode=None, path=None):
    """Возвращает (settings, logs, notify, history) для режима."""
    if path is not None:
        mode = 'db'
    mode = mode or raw_storage_mode()
    if mode == 'file':
        return (FileSettingsStore(), FileLogStore(), FileNotifyStore(), FileHistoryStore())
    return (
        DBSettingsStore(path), DBLogStore(path), DBNotifyStore(path),
        DBHistoryStore(path),
    )


def get_settings_store(mode=None, path=None):
    return get_stores(mode, path)[0]


def get_log_store(mode=None, path=None):
    return get_stores(mode, path)[1]


def get_notify_store(mode=None, path=None):
    return get_stores(mode, path)[2]


def get_history_store(mode=None, path=None):
    return get_stores(mode, path)[3]


def _load_app_state(mode: str) -> dict:
    if mode == 'file':
        data = _read_json(os.path.join(app_paths.app_data_dir(), 'app_state.json'), {})
        return data if isinstance(data, dict) else {}
    conn = None
    try:
        conn = _bootstrap_conn()
        rows = conn.execute("SELECT key, value FROM app_state").fetchall()
        result = {}
        for row in rows:
            try:
                result[row['key']] = json.loads(row['value'])
            except Exception:  # noqa: BLE001
                pass
        return result
    except Exception:  # noqa: BLE001
        return {}
    finally:
        if conn is not None:
            conn.close()


def _save_app_state(mode: str, state: dict) -> None:
    if mode == 'file':
        _write_json_atomic(
            os.path.join(app_paths.app_data_dir(), 'app_state.json'), state
        )
        return
    conn = None
    try:
        conn = _bootstrap_conn()
        for key, value in state.items():
            conn.execute(
                "INSERT INTO app_state(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), json.dumps(value, ensure_ascii=False)),
            )
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def export_data(mode: str) -> dict:
    """Выгружает все данные режима для переноса в другое хранилище."""
    settings, logs, notify, history = get_stores(mode)
    return {
        'settings': settings.load(),
        'logs': logs.recent(limit=1000000),
        'notify': notify.load(),
        'history': history.rows(),
        'app_state': _load_app_state(mode),
    }


def import_data(mode: str, data: dict) -> None:
    """Записывает данные в хранилище, не затирая уже существующие записи."""
    settings, logs, notify, history = get_stores(mode)
    if data.get('settings'):
        settings.save(data['settings'])
    existing_logs = logs.recent(limit=1000000)
    seen_logs = {(r.get('created_at'), r.get('message')) for r in existing_logs}
    for row in data.get('logs') or []:
        key = (row.get('created_at'), row.get('message'))
        if key in seen_logs:
            continue
        seen_logs.add(key)
        logs.add(row.get('level', 'INFO'), row.get('logger', 'app'),
                 row.get('message', ''), row.get('created_at', ''))
    existing_notify = notify.load()
    seen_notify = {
        (e.get('time'), e.get('kind'), e.get('channel'), e.get('subject'))
        for e in existing_notify if isinstance(e, dict)
    }
    for entry in data.get('notify') or []:
        if not isinstance(entry, dict):
            continue
        key = (entry.get('time'), entry.get('kind'), entry.get('channel'),
               entry.get('subject'))
        if key in seen_notify:
            continue
        seen_notify.add(key)
        notify.add(entry)
    existing_history = {
        tuple(row) for row in history.rows()
    }
    new_rows = []
    for row in data.get('history') or []:
        tup = tuple(row)
        if tup not in existing_history:
            new_rows.append(tup)
            existing_history.add(tup)
    if new_rows:
        history.append_rows(new_rows)
    state = data.get('app_state') or {}
    state.pop(STORAGE_MODE_KEY, None)
    if state:
        current = _load_app_state(mode)
        merged = dict(state)
        merged.update(current)
        _save_app_state(mode, merged)


def migrate_storage_data(source: str, target: str) -> None:
    """Переносит данные из одного режима в другой перед переключением."""
    source = 'file' if str(source) == 'file' else 'db'
    target = 'file' if str(target) == 'file' else 'db'
    if source == target:
        return
    try:
        data = export_data(source)
        import_data(target, data)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось перенести данные хранилища %s → %s: %s",
                       source, target, exc)


def set_mode(mode: str) -> str:
    """Меняет режим хранения и переносит данные между файлами и базой."""
    target = 'file' if str(mode or '').strip().lower() == 'file' else 'db'
    current = raw_storage_mode()
    if current != target:
        migrate_storage_data(current, target)
    return _save_raw_mode(target)


# Совместимость со старым именем.
migrate_mode = migrate_storage_data
