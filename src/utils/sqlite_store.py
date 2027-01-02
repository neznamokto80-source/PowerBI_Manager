# -*- coding: utf-8 -*-
"""Низкоуровневая работа с общей базой SQLite приложения."""

import os
import sqlite3
import threading

_SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        level TEXT NOT NULL,
        logger TEXT NOT NULL,
        message TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(id DESC)",
    """
    CREATE TABLE IF NOT EXISTS notify_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        time TEXT NOT NULL,
        kind TEXT NOT NULL,
        channel TEXT NOT NULL,
        ok INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT '',
        subject TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS refresh_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        finished_at TEXT NOT NULL,
        mode TEXT NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL,
        duration_sec REAL,
        error_reason TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
)

_init_lock = threading.RLock()
_initialized_paths = set()


def ensure_schema(conn):
    """Создаёт таблицы, если их ещё нет."""
    for statement in _SCHEMA_SQL:
        conn.execute(statement)


def connect(path: str):
    """Открывает новое соединение SQLite и проверяет схему."""
    path = os.path.abspath(path)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    with _init_lock:
        if path not in _initialized_paths:
            ensure_schema(conn)
            conn.commit()
            _initialized_paths.add(path)
        else:
            ensure_schema(conn)
    return conn
