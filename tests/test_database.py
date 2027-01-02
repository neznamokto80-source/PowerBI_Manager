"""Тесты общей базы SQLite: настройки, логи, миграция старых файлов."""

import json
import logging
import os
import sqlite3
import tempfile
import unittest

from src.utils import database
from src.utils.refresh_history import RefreshHistory


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, database.DB_FILE)
        self._orig_appdata = os.environ.get('APPDATA')
        self.appdata = os.path.join(self.tmp.name, 'AppData')
        os.makedirs(self.appdata)
        os.environ['APPDATA'] = self.appdata

    def tearDown(self):
        if self._orig_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._orig_appdata
        self.tmp.cleanup()

    def test_settings_roundtrip(self):
        self.assertIsNone(database.load_settings_data(path=self.db))
        data = {'theme': 'Тёмная', 'telegram': {'enabled': False}}
        self.assertTrue(database.save_settings_data(data, path=self.db))
        self.assertEqual(database.load_settings_data(path=self.db), data)
        data['theme'] = 'Светлая'
        self.assertTrue(database.save_settings_data(data, path=self.db))
        self.assertEqual(database.load_settings_data(path=self.db)['theme'],
                         'Светлая')

    def test_logs_add_recent_clear(self):
        database.add_log('INFO', 'test', 'первая строка', path=self.db)
        database.add_log('ERROR', 'test', 'вторая строка', path=self.db)
        rows = database.recent_logs(10, path=self.db)
        self.assertEqual([r['message'] for r in rows],
                         ['первая строка', 'вторая строка'])
        self.assertEqual(rows[1]['level'], 'ERROR')
        database.clear_logs(path=self.db)
        self.assertEqual(database.recent_logs(10, path=self.db), [])

    def test_sqlite_log_handler_writes_to_db(self):
        from src.utils.log_handler import SQLiteLogHandler
        handler = SQLiteLogHandler()
        record = logging.LogRecord(
            'app', logging.INFO, __file__, 1, 'сообщение %s',
            ('token=123456:AAEsecretTokenValue123',), None
        )
        handler.emit(record)
        rows = database.recent_logs(20)
        self.assertTrue(rows)
        self.assertNotIn('AAEsecretTokenValue123', rows[-1]['message'])
        database.clear_logs()

    def test_file_storage_mode(self):
        try:
            self.assertEqual(database.get_storage_mode(), 'db')
            self.assertEqual(database.set_storage_mode('file'), 'file')
            self.assertEqual(database.get_storage_mode(), 'file')
            data = {'theme': 'Файловая тема'}
            self.assertTrue(database.save_settings_data(data))
            settings_file = os.path.join(
                self.appdata, 'PowerBIManager', 'settings.json'
            )
            self.assertTrue(os.path.isfile(settings_file))
            self.assertEqual(database.load_settings_data(), data)

            database.add_log('INFO', 'fileapp', 'строка в файле')
            rows = database.recent_logs(10)
            self.assertEqual(rows[-1]['message'], 'строка в файле')
            self.assertTrue(os.path.isfile(os.path.join(
                self.appdata, 'PowerBIManager', 'logs', 'powerbi_monitor.log'
            )))
            database.clear_logs()
            self.assertEqual(database.recent_logs(10), [])

            database.add_notify_entry({'time': '01.01.2027', 'kind': 'test',
                                       'channel': 'email', 'ok': True,
                                       'status': 'ok', 'subject': ''})
            self.assertEqual(database.load_notify_history()[0]['kind'], 'test')
            database.clear_notify_history()
            self.assertEqual(database.load_notify_history(), [])

            history = RefreshHistory()
            try:
                history.add('server', 'Report', 'Completed')
                self.assertEqual(history.count(), 1)
                self.assertTrue(os.path.isfile(history.db_path))
                self.assertTrue(history.db_path.endswith('refresh_history.sqlite3'))
            finally:
                history.close()
        finally:
            database.set_storage_mode('db')

    def test_migrate_legacy_files(self):
        old_settings = {'theme': 'Старая тема', 'monitor_interval_sec': 15}
        with open(os.path.join(self.tmp.name, 'settings.json'), 'w',
                  encoding='utf-8') as handle:
            json.dump(old_settings, handle)
        with open(os.path.join(self.tmp.name, 'notify_history.json'), 'w',
                  encoding='utf-8') as handle:
            json.dump([
                {'time': '01.01.2027 10:00:00', 'kind': 'Ручная отправка',
                 'channel': 'email', 'ok': True, 'status': 'отправлено',
                 'subject': 'тест'},
                {'time': '31.12.2026 09:00:00', 'kind': 'По расписанию',
                 'channel': 'telegram', 'ok': False, 'status': 'ошибка',
                 'subject': ''},
            ], handle, ensure_ascii=False)
        old_history_path = os.path.join(self.tmp.name,
                                        'refresh_history.sqlite3')
        old = sqlite3.connect(old_history_path)
        old.execute(
            "CREATE TABLE refresh_results (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " finished_at TEXT NOT NULL, mode TEXT NOT NULL, name TEXT NOT NULL,"
            " status TEXT NOT NULL, duration_sec REAL, error_reason TEXT)"
        )
        old.execute(
            "INSERT INTO refresh_results(finished_at, mode, name, status,"
            " duration_sec, error_reason) VALUES (?, ?, ?, ?, ?, ?)",
            ('2027-01-01 10:00:00', 'service', 'Dataset', 'Completed',
             5.0, ''),
        )
        old.commit()
        old.close()
        os.makedirs(os.path.join(self.tmp.name, 'logs'))
        with open(os.path.join(self.tmp.name, 'logs', 'powerbi_monitor.log'),
                  'w', encoding='utf-8') as handle:
            handle.write(
                '2027-01-01 10:00:00,123 - app - INFO - полезная строка\n'
                'просто текст\n'
            )

        conn = database.open_connection(self.db)
        conn.close()

        self.assertEqual(database.load_settings_data(path=self.db), old_settings)
        entries = database.load_notify_history(path=self.db)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]['kind'], 'Ручная отправка')
        self.assertTrue(entries[0]['ok'])
        self.assertEqual(entries[1]['kind'], 'По расписанию')
        logs = database.recent_logs(10, path=self.db)
        self.assertEqual(len(logs), 2)
        self.assertTrue(any('полезная строка' in row['message'] for row in logs))
        history = RefreshHistory(self.db)
        try:
            self.assertEqual(history.count(), 1)
            self.assertEqual(history.recent()[0]['name'], 'Dataset')
        finally:
            history.close()
        for name in ('settings.json', 'notify_history.json',
                     'refresh_history.sqlite3', 'logs/powerbi_monitor.log'):
            self.assertFalse(
                os.path.isfile(os.path.join(self.tmp.name, *name.split('/')))
            )


if __name__ == '__main__':
    unittest.main()
