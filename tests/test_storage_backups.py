"""Тесты хранилищ: миграция при смене режима, ротация логов, копии и аудит."""

import os
import tempfile
import unittest
from unittest import mock

from src.utils import audit, backups, database, storage
from src.utils.refresh_history import RefreshHistory


class StorageMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_appdata = os.environ.get('APPDATA')
        os.environ['APPDATA'] = self.tmp.name
        self._orig_mode = database.get_storage_mode()
        database.set_storage_mode('db')

    def tearDown(self):
        database.set_storage_mode(self._orig_mode or 'db')
        if self._orig_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._orig_appdata
        self.tmp.cleanup()

    def test_migrates_settings_logs_notify_history_on_mode_switch(self):
        database.save_settings_data({'theme': 'Тёмная'})
        database.add_log('INFO', 'mig', 'строка до переноса')
        database.add_notify_entry({'time': '01.01.2027', 'kind': 'k',
                                   'channel': 'email', 'ok': True,
                                   'status': 'ok', 'subject': 's'})
        history = RefreshHistory()
        history.add('server', 'Report', 'Completed')
        history.close()

        database.set_storage_mode('file')
        self.assertEqual(storage.raw_storage_mode(), 'file')
        self.assertEqual(database.load_settings_data(), {'theme': 'Тёмная'})
        self.assertTrue(any(r['message'] == 'строка до переноса'
                            for r in database.recent_logs(50)))
        self.assertEqual(database.load_notify_history()[0]['kind'], 'k')
        file_history = RefreshHistory()
        try:
            self.assertEqual(file_history.count(), 1)
            file_history.add('server', 'FileReport', 'Completed')
        finally:
            file_history.close()

        database.add_log('INFO', 'mig', 'строка в файле')
        database.set_storage_mode('db')
        self.assertTrue(any(r['message'] == 'строка в файле'
                            for r in database.recent_logs(50)))
        db_history = RefreshHistory()
        try:
            self.assertEqual(db_history.count(), 2)
        finally:
            db_history.close()

    def test_file_log_rotation_limits_size(self):
        log_path = os.path.join(self.tmp.name, 'logs', 'test.log')
        store = storage.FileLogStore(log_path, max_bytes=300, backups=2)
        for index in range(30):
            store.add('INFO', 'rot', 'сообщение номер %d' % index)
        self.assertTrue(os.path.isfile(log_path))
        self.assertTrue(os.path.isfile(log_path + '.1'))
        self.assertTrue(os.path.isfile(log_path + '.2'))
        # Ротация идёт перед записью: файл ограничен размером и одной строкой.
        self.assertLessEqual(os.path.getsize(log_path), 300 + 200)
        self.assertTrue(store.recent(100))


class BackupAndAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_appdata = os.environ.get('APPDATA')
        os.environ['APPDATA'] = self.tmp.name
        self._orig_mode = database.get_storage_mode()
        database.set_storage_mode('db')
        database.save_app_state(backups.BACKUP_JOURNAL_KEY, [])
        audit.clear_operations()

    def tearDown(self):
        database.clear_logs()
        if self._orig_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._orig_appdata
        self.tmp.cleanup()

    def test_backup_path_uses_settings_prefix_suffix_and_journal(self):
        cfg = {
            'backups_enabled': True,
            'backups_dir': os.path.join(self.tmp.name, 'copies'),
            'backups_prefix': 'old_',
            'backups_suffix': '_archive',
            'backups_timestamp': False,
            'backups_keep': 5,
        }
        path = backups.build_backup_path('Sales', cfg)
        self.assertTrue(os.path.basename(path).startswith('old_Sales_archive'))
        self.assertTrue(path.endswith('.pbix'))
        entry = {'time': '01.01.2027', 'report_name': 'Sales',
                 'report_id': 'r1', 'report_type': 'PowerBIReports',
                 'path': path, 'size': 10}
        backups.record_backup(entry)
        self.assertEqual(backups.list_backups()[0]['report_name'], 'Sales')

    def test_audit_records_user_action_result(self):
        audit.log_operation('Загрузка отчёта', 'Sales', 'ok', 'details')
        items = audit.list_operations()
        self.assertEqual(items[0]['user'], audit.current_user())
        self.assertEqual(items[0]['action'], 'Загрузка отчёта')
        self.assertEqual(items[0]['result'], 'ok')


class ReportApiPayloadTest(unittest.TestCase):
    def test_update_and_rename_use_separate_payload_methods(self):
        from src.core.powerbi_report_server_client import PowerBIReportServerClient
        payload = PowerBIReportServerClient.build_report_metadata_payload(
            'rep 1', 'New', '/Folder/'
        )
        self.assertEqual(payload, {
            '@odata.type': '#Model.PowerBIReport',
            'Id': 'rep 1', 'Name': 'New', 'Path': '/Folder/New',
        })
        self.assertEqual(
            PowerBIReportServerClient.report_metadata_endpoint('rep 1'),
            'PowerBIReports(rep%201)',
        )


if __name__ == '__main__':
    unittest.main()
