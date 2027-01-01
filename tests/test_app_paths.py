"""Тесты папки данных: по умолчанию, своя папка, перенос файлов."""

import json
import os
import tempfile
import unittest

from src.utils import app_paths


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

    def test_custom_dir_and_reset(self):
        custom = os.path.join(self.tmp.name, 'Мои данные')
        app_paths.set_data_dir(custom)
        self.assertEqual(app_paths.app_data_dir(), custom)
        self.assertTrue(app_paths.log_file_path().startswith(custom))
        location = os.path.join(self.appdata, 'PowerBIManager', 'location.json')
        with open(location, 'r', encoding='utf-8') as f:
            self.assertEqual(json.load(f)['data_dir'], os.path.abspath(custom))

        app_paths.set_data_dir(app_paths.default_data_dir())
        self.assertEqual(app_paths.app_data_dir(), os.path.join(self.appdata, 'PowerBIManager'))
        self.assertFalse(os.path.isfile(location))

    def test_migrate_data(self):
        old_dir = os.path.join(self.tmp.name, 'old')
        new_dir = os.path.join(self.tmp.name, 'new')
        os.makedirs(os.path.join(old_dir, 'logs'))
        with open(os.path.join(old_dir, 'settings.json'), 'w', encoding='utf-8') as f:
            f.write('{"theme": "test"}')
        with open(os.path.join(old_dir, 'logs', 'powerbi_monitor.log'), 'w', encoding='utf-8') as f:
            f.write('log line')

        app_paths.migrate_data(old_dir, new_dir)
        self.assertTrue(os.path.isfile(os.path.join(new_dir, 'settings.json')))
        self.assertTrue(os.path.isfile(os.path.join(new_dir, 'logs', 'powerbi_monitor.log')))

        # Существующие файлы в новой папке не перезаписываются.
        with open(os.path.join(new_dir, 'settings.json'), 'w', encoding='utf-8') as f:
            f.write('{"theme": "new"}')
        app_paths.migrate_data(old_dir, new_dir)
        with open(os.path.join(new_dir, 'settings.json'), 'r', encoding='utf-8') as f:
            self.assertEqual(f.read(), '{"theme": "new"}')


if __name__ == '__main__':
    unittest.main()
