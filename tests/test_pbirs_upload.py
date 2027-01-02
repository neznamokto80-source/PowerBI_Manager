"""Тесты загрузки отчёта PBIRS: папка, откат, резервная копия и отмена."""

import os
import tempfile
import unittest
from unittest import mock

from src.operations.pbirs_operations import PBIRSOperations
from src.utils.background import CancelToken, TaskCancelled


class FakeCombo:
    def currentText(self):
        return '/folder1/folder12'

    def findText(self, text):
        return 0 if text == '/folder1/folder12/12' else -1

    def setCurrentIndex(self, index):
        self.index = index


class FakeClient:
    def __init__(self):
        self.ensured = []
        self.created = []
        self.uploaded = []
        self.deleted = []
        self.downloaded = []

    def create_report(self, name, path):
        self.created.append((name, path))
        return 'rep-1'

    def upload_report_content(self, report_id, file_path):
        self.uploaded.append((report_id, file_path))

    def delete_report(self, report_id, report_type='PowerBIReports'):
        self.deleted.append((report_id, report_type))

    def download_report_content(self, report_id, report_type='PowerBIReports'):
        self.downloaded.append((report_id, report_type))
        return b'old-content'

    def ensure_folder_path(self, folder):
        self.ensured.append(folder)
        return folder


class FakeWindow:
    def __init__(self):
        self.client = FakeClient()
        self.workspace_combo = FakeCombo()
        self.messages = []
        self.reloaded = 0

    def log_message(self, message, level='info'):
        self.messages.append(message)

    def load_pbirs_reports(self):
        self.reloaded += 1


class FailingUploadClient(FakeClient):
    def upload_report_content(self, report_id, file_path):
        self.uploaded.append((report_id, file_path))
        raise RuntimeError('network error')


class FlakyUploadClient(FakeClient):
    def __init__(self):
        super().__init__()
        self._failed = False

    def upload_report_content(self, report_id, file_path):
        self.uploaded.append((report_id, file_path))
        if not self._failed:
            self._failed = True
            raise RuntimeError('network error')


class CancelOnCreateClient(FakeClient):
    def __init__(self, token):
        super().__init__()
        self.token = token

    def create_report(self, name, path):
        result = super().create_report(name, path)
        self.token.cancel()
        return result


class PBIRSUploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._appdata = os.environ.get('APPDATA')
        os.environ['APPDATA'] = self.tmp.name

    def tearDown(self):
        if self._appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._appdata
        self.tmp.cleanup()

    def test_upload_uses_selected_folder_and_passes_files(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        with mock.patch(
            'src.operations.pbirs_operations.QFileDialog.getOpenFileNames',
            return_value=(['C:/tmp/Sales.pbix'], ''),
        ), mock.patch(
            'src.operations.pbirs_operations.QInputDialog.getText',
            return_value=('folder1/folder12/12', True),
        ) as ask, mock.patch.object(ops, '_start_upload_worker') as worker:
            ops.upload_pbirs_report()
        self.assertEqual(ask.call_args.kwargs['text'], '/folder1/folder12')
        worker.assert_called_once()
        files, folder = worker.call_args.args[:2]
        self.assertEqual(files, ['C:/tmp/Sales.pbix'])
        self.assertEqual(folder, 'folder1/folder12/12')

    def test_upload_explicit_tree_folder_skips_folder_dialog(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        with mock.patch(
            'src.operations.pbirs_operations.QFileDialog.getOpenFileNames',
            return_value=(['C:/tmp/Sales.pbix'], ''),
        ), mock.patch(
            'src.operations.pbirs_operations.QInputDialog.getText',
        ) as ask, mock.patch.object(ops, '_start_upload_worker') as worker:
            ops.upload_pbirs_report('/folder1/folder12')
        ask.assert_not_called()
        self.assertEqual(worker.call_args.args[1], '/folder1/folder12')

    def test_failed_upload_deletes_empty_report(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        client = FailingUploadClient()
        with self.assertRaises(RuntimeError) as ctx:
            ops._upload_one_report(client, 'C:/tmp/Sales.pbix', '/F')
        self.assertIn('Пустой отчёт удалён', str(ctx.exception))
        self.assertEqual(client.deleted, [('rep-1', 'PowerBIReports')])

    def test_cancel_before_content_upload_deletes_empty_report(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        token = CancelToken()
        client = CancelOnCreateClient(token)
        with self.assertRaises(TaskCancelled):
            ops._upload_one_report(client, 'C:/tmp/Sales.pbix', '/F', token=token)
        self.assertEqual(client.created, [('Sales', '/F/Sales')])
        self.assertEqual(client.deleted, [('rep-1', 'PowerBIReports')])

    def test_failed_replace_restores_backup(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        client = FlakyUploadClient()
        report = {'Id': 'old-1', 'Name': 'Sales', 'ReportType': 'PowerBIReports',
                  'Path': '/F/Sales'}
        with self.assertRaises(RuntimeError) as ctx:
            ops._upload_one_report(
                client, 'C:/tmp/Sales.pbix', '/F', existing_report=report
            )
        self.assertEqual(client.downloaded, [('old-1', 'PowerBIReports')])
        self.assertIn('восстановлен', str(ctx.exception))
        self.assertEqual(len(client.uploaded), 2)
        backup_path = client.uploaded[1][1]
        self.assertTrue(os.path.isfile(backup_path))
        with open(backup_path, 'rb') as handle:
            self.assertEqual(handle.read(), b'old-content')

    def test_server_change_snapshot_notifies(self):
        from src.utils import database
        window = FakeWindow()
        window._connected = True
        ops = PBIRSOperations(window)
        old = {
            'r1': {'name': 'A', 'path': '/F/A', 'modified': '1'},
            'r2': {'name': 'B', 'path': '/F/B', 'modified': '1'},
        }
        database.save_app_state('pbirs_reports_snapshot', old)
        new = [
            {'Id': 'r1', 'Name': 'A', 'Path': '/F/A', 'ModifiedDate': '2'},
            {'Id': 'r3', 'Name': 'C', 'Path': '/F/C', 'ModifiedDate': '1'},
        ]
        ops._notify_pbirs_changes(new)
        text = '\n'.join(window.messages)
        self.assertIn('новых 1', text)
        self.assertIn('удалено 1', text)
        self.assertIn('изменено 1', text)
        self.assertEqual(window.pbirs_change_flags.get('r1'), 'changed')
        self.assertEqual(window.pbirs_change_flags.get('r3'), 'new')

    def test_replace_success_keeps_backup(self):
        window = FakeWindow()
        ops = PBIRSOperations(window)
        client = FakeClient()
        report = {'Id': 'old-1', 'Name': 'Sales', 'ReportType': 'PowerBIReports',
                  'Path': '/F/Sales'}
        info = ops._upload_one_report(
            client, 'C:/tmp/Sales.pbix', '/F', existing_report=report
        )
        self.assertTrue(info['ok'])
        self.assertTrue(info['replaced'])
        self.assertTrue(os.path.isfile(info['backup']))
        self.assertEqual(client.created, [])
        self.assertEqual(client.uploaded, [('old-1', 'C:/tmp/Sales.pbix')])


if __name__ == '__main__':
    unittest.main()
