"""Тесты папки данных: по умолчанию, своя папка, перенос базы SQLite."""

import json
import os
import tempfile
import unittest

from src.utils import app_paths, database


class DataDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.appdata = os.path.join(self.tmp.name, 'AppData')
        os.makedirs(self.appdata)
        self._orig_appdata = os.environ.get('APPDATA')
        os.environ['APPDATA'] = self.appdata

    def tearDown(self):
        if self._orig_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._orig_appdata
        self.tmp.cleanup()

    def test_default_dir(self):
        expected = os.path.join(self.appdata, 'PowerBIManager')
        self.assertEqual(app_paths.app_data_dir(), expected)
        self.assertEqual(app_paths.get_data_dir_setting(), '')
        self.assertEqual(app_paths.database_path(),
                         os.path.join(expected, 'powerbimanager.db'))

    def test_custom_dir_and_reset(self):
        custom = os.path.join(self.tmp.name, 'Мои данные')
        app_paths.set_data_dir(custom)
        self.assertEqual(app_paths.app_data_dir(), custom)
        self.assertEqual(app_paths.get_data_dir_setting(), os.path.abspath(custom))
        self.assertTrue(app_paths.log_file_path().startswith(custom))
        # Указатель хранится в базе SQLite, а не в location.json.
        location = os.path.join(self.appdata, 'PowerBIManager', 'location.json')
        self.assertFalse(os.path.isfile(location))

        app_paths.set_data_dir(app_paths.default_data_dir())
        self.assertEqual(app_paths.app_data_dir(),
                         os.path.join(self.appdata, 'PowerBIManager'))
        self.assertEqual(app_paths.get_data_dir_setting(), '')

    def test_legacy_location_json_migrates_to_db(self):
        default_dir = os.path.join(self.appdata, 'PowerBIManager')
        os.makedirs(default_dir, exist_ok=True)
        custom = os.path.join(self.tmp.name, 'Старая папка')
        with open(os.path.join(default_dir, 'location.json'), 'w',
                  encoding='utf-8') as handle:
            json.dump({'data_dir': os.path.abspath(custom)}, handle)
        self.assertEqual(app_paths.app_data_dir(), os.path.abspath(custom))
        self.assertFalse(
            os.path.isfile(os.path.join(default_dir, 'location.json'))
        )
        self.assertEqual(app_paths.get_data_dir_setting(), os.path.abspath(custom))
        app_paths.set_data_dir('')

    def test_migrate_data(self):
        old_dir = os.path.join(self.tmp.name, 'old')
        new_dir = os.path.join(self.tmp.name, 'new')
        os.makedirs(os.path.join(old_dir, 'logs'))
        with open(os.path.join(old_dir, 'settings.json'), 'w',
                  encoding='utf-8') as handle:
            handle.write('{"theme": "test"}')
        with open(os.path.join(old_dir, 'logs', 'powerbi_monitor.log'), 'w',
                  encoding='utf-8') as handle:
            handle.write('log line')

        app_paths.migrate_data(old_dir, new_dir)
        new_db = os.path.join(new_dir, 'powerbimanager.db')
        self.assertTrue(os.path.isfile(new_db))
        self.assertEqual(database.load_settings_data(path=new_db),
                         {'theme': 'test'})
        logs = database.recent_logs(path=new_db)
        self.assertTrue(any('log line' in row['message'] for row in logs))
        self.assertFalse(os.path.isfile(os.path.join(old_dir, 'settings.json')))

        # Существующая база в новой папке не перезаписывается.
        database.save_settings_data({'theme': 'new'}, path=new_db)
        app_paths.migrate_data(old_dir, new_dir)
        self.assertEqual(database.load_settings_data(path=new_db),
                         {'theme': 'new'})


if __name__ == '__main__':
    unittest.main()
