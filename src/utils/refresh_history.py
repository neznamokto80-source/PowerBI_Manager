#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Локальная история результатов обновлений (SQLite).

Хранит записи, которые собрало наблюдение за обновлением:
время окончания, режим, имя, статус, длительность наблюдения.
Есть фильтры, экспорт в CSV и Excel, очистка старых записей.
"""

import csv
import logging
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from src.utils import app_paths, database, storage
from src.utils.xlsx_writer import write_xlsx

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS refresh_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    finished_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    duration_sec REAL,
    error_reason TEXT
)
"""

_CSV_HEADERS = [
    'Завершено', 'Режим', 'Имя', 'Статус', 'Длительность, с', 'Причина',
]


def _date_bound(value, end: bool) -> str:
    """Приводит дату фильтра к строке 'YYYY-MM-DD HH:MM:SS'."""
    if isinstance(value, datetime):
        text = value.strftime('%Y-%m-%d %H:%M:%S')
    elif hasattr(value, 'isoformat'):
        text = value.isoformat()
    else:
        text = str(value).strip()
    if len(text) == 10:
        text += ' 23:59:59' if end else ' 00:00:00'
    return text


class RefreshHistory:
    """Хранилище результатов обновлений в SQLite."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path == ':memory:':
            self.db_path = ':memory:'
            self._conn = sqlite3.connect(':memory:')
            self._conn.execute(_SCHEMA)
        else:
            store = storage.get_history_store(path=db_path)
            self.db_path = store.db_path()
            self._conn = store.connect()
            self._conn.execute(_SCHEMA)
        self._ensure_columns()
        self._conn.commit()

    def _ensure_columns(self) -> None:
        """Добавляет новые колонки в старую базу."""
        columns = {
            row[1] for row in
            self._conn.execute('PRAGMA table_info(refresh_results)').fetchall()
        }
        if 'error_reason' not in columns:
            self._conn.execute(
                'ALTER TABLE refresh_results ADD COLUMN error_reason TEXT'
            )

    def add(self, mode: str, name: str, status: str,
            duration_sec: Optional[float] = None,
            finished_at: Optional[str] = None,
            error_reason: Optional[str] = None) -> None:
        """Добавляет запись о завершённом обновлении."""
        finished_at = finished_at or datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        self._conn.execute(
            "INSERT INTO refresh_results "
            "(finished_at, mode, name, status, duration_sec, error_reason) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (finished_at, mode, str(name), str(status), duration_sec,
             str(error_reason or '')),
        )
        self._conn.commit()

    def recent(self, limit: int = 500) -> List[Dict[str, Any]]:
        """Возвращает последние записи (сначала новые)."""
        return self.query(limit=limit)

    def query(self, date_from=None, date_to=None, name: str = '',
              status: str = '', limit: int = 500) -> List[Dict[str, Any]]:
        """Возвращает записи с фильтром по датам, имени и статусу."""
        sql = ("SELECT finished_at, mode, name, status, duration_sec, error_reason "
               "FROM refresh_results WHERE 1=1")
        params: List[Any] = []
        if date_from:
            sql += " AND finished_at >= ?"
            params.append(_date_bound(date_from, end=False))
        if date_to:
            sql += " AND finished_at <= ?"
            params.append(_date_bound(date_to, end=True))
        if name and str(name).strip():
            sql += " AND name LIKE ?"
            params.append(f"%{str(name).strip()}%")
        if status and str(status).strip():
            sql += " AND status LIKE ?"
            params.append(f"%{str(status).strip()}%")
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        cursor = self._conn.execute(sql, params)
        return [
            {
                'finished_at': row[0],
                'mode': row[1],
                'name': row[2],
                'status': row[3],
                'duration_sec': row[4],
                'error_reason': row[5] or '',
            }
            for row in cursor.fetchall()
        ]

    def count(self) -> int:
        cursor = self._conn.execute("SELECT COUNT(*) FROM refresh_results")
        return int(cursor.fetchone()[0])

    def delete_older_than(self, days: int) -> int:
        """Удаляет записи старше указанного числа дней. Возвращает число удалённых."""
        cutoff = (datetime.now() - timedelta(days=int(days))).strftime('%Y-%m-%d %H:%M:%S')
        cursor = self._conn.execute(
            "DELETE FROM refresh_results WHERE finished_at < ?", (cutoff,)
        )
        self._conn.commit()
        return int(cursor.rowcount or 0)

    def clear(self) -> int:
        """Удаляет все записи. Возвращает число удалённых."""
        total = self.count()
        self._conn.execute("DELETE FROM refresh_results")
        self._conn.commit()
        return total

    def _rows_for_export(self, rows=None):
        rows = rows if rows is not None else self.recent(limit=100000)
        result = []
        for row in rows:
            duration = row.get('duration_sec')
            result.append([
                row.get('finished_at', ''),
                row.get('mode', ''),
                row.get('name', ''),
                row.get('status', ''),
                '' if duration is None else round(float(duration), 1),
                row.get('error_reason', ''),
            ])
        return result

    def export_csv(self, path: str, rows=None) -> int:
        """Сохраняет историю в CSV. Возвращает число записей."""
        data_rows = self._rows_for_export(rows)
        with open(path, 'w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle, delimiter=';')
            writer.writerow(_CSV_HEADERS)
            writer.writerows(data_rows)
        return len(data_rows)

    def export_xlsx(self, path: str, rows=None) -> int:
        """Сохраняет историю в Excel (.xlsx). Возвращает число записей."""
        data_rows = self._rows_for_export(rows)
        return write_xlsx(path, _CSV_HEADERS, data_rows, sheet_name='История')

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass
