"""UI-тесты фоновой загрузки PBIRS: прогресс, отмена, откат, повтор, перенос."""

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import shutil
import tempfile
import time
import unittest
from unittest import mock

from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget
from PyQt5.QtTest import QTest

from src.operations.pbirs_operations import PBIRSOperations
from src.ui.mixins.task_progress import TaskProgressMixin
from src.ui.widgets.operation_panel import OperationPanel
from src.utils import audit, backups, database


class FakeCombo:
    def currentText(self):
        return '/F'

    def count(self):
        return 2

    def itemText(self, index):
        return '/' if index == 0 else '/F'

    def findText(self, text):
        return 0 if text == '/' else (1 if text == '/F' else -1)


class FakeClient:
    def __init__(self):
        self.created = []
        self.uploaded = []
        self.deleted = []
        self.downloaded = []
        self.updated = []

    def create_report(self, name, path):
        self.created.append((name, path))
        return 'rep-new'

    def upload_report_content(self, report_id, file_path):
        self.uploaded.append((report_id, file_path))

    def delete_report(self, report_id, report_type='PowerBIReports'):
        self.deleted.append((report_id, report_type))

    def download_report_content(self, report_id, report_type='PowerBIReports'):
        self.downloaded.append((report_id, report_type))
        return b'old-content'

    def ensure_folder_path(self, folder):
        return folder

    def update_report(self, report_id, name, folder='/', report_type='PowerBIReports'):
        self.updated.append((report_id, name, folder, report_type))


class SlowClient(FakeClient):
    def create_report(self, name, path):
        time.sleep(0.15)
        return super().create_report(name, path)


class FlakyClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.failed_once = False

    def upload_report_content(self, report_id, file_path):
        if not self.failed_once:
            self.failed_once = True
            self.uploaded.append((report_id, file_path))
            raise ConnectionError('связь потеряна')
        super().upload_report_content(report_id, file_path)


class ReplaceFlakyClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def upload_report_content(self, report_id, file_path):
        self.calls += 1
        self.uploaded.append((report_id, file_path))
        if self.calls == 1:
            raise ConnectionError('связь потеряна')


class HostWindow(QWidget, TaskProgressMixin):
    def __init__(self, client):
        super().__init__()
        self.client = client
        self.workspace_combo = FakeCombo()
        self.pbirs_reports = []
        self.messages = []
        self.current_mode = 'server'
        self._connected = False
        self.operation_panel = OperationPanel(self)
        self._init_task_progress()

    def log_message(self, message, level='info'):
        self.messages.append(str(message))

    def show_toast(self, *args, **kwargs):
        pass


class PBIRSUIOperationsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_appdata = os.environ.get('APPDATA')
        os.environ['APPDATA'] = self.tmp.name
        self.pbix = os.path.join(self.tmp.name, 'Sales.pbix')
        with open(self.pbix, 'wb') as handle:
            handle.write(b'new-content')

    def tearDown(self):
        if self._orig_appdata is None:
            os.environ.pop('APPDATA', None)
        else:
            os.environ['APPDATA'] = self._orig_appdata
        self.tmp.cleanup()

    def _wait(self, predicate, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return True
            QTest.qWait(10)
        self.app.processEvents()
        return predicate()

    def test_progress_per_file_and_double_click_blocked(self):
        window = HostWindow(FakeClient())
        ops = PBIRSOperations(window)
        ops._start_upload_worker([self.pbix], '/F')
        ops._start_upload_worker([self.pbix], '/F')
        self.assertTrue(self._wait(lambda: not ops._upload_in_progress))
        self.assertEqual(len(window.client.created), 1)
        self.assertIn('Загрузка уже выполняется', '\n'.join(window.messages))
        self.assertEqual(window.operation_panel.files_table.rowCount(), 1)
        self.assertEqual(window.operation_panel.files_table.item(0, 1).text(), 'Готово')
        self.assertIn('Загружено: 1', window.operation_panel.summary_label.text())

    def test_cancel_operation_in_ui(self):
        window = HostWindow(SlowClient())
        ops = PBIRSOperations(window)
        ops._start_upload_worker([self.pbix], '/F')
        window.cancel_current_task()
        self.assertTrue(self._wait(lambda: not ops._upload_in_progress))
        self.assertIn('Отмен', window.operation_panel.summary_label.text())
        self.assertEqual(window.operation_panel.progress.value(), 0)

    def test_error_and_retry_without_modal_question(self):
        window = HostWindow(FlakyClient())
        ops = PBIRSOperations(window)
        with mock.patch.object(QMessageBox, 'question',
                               side_effect=AssertionError('модальный вопрос')):
            ops._start_upload_worker([self.pbix], '/F')
            self.assertTrue(self._wait(
                lambda: not ops._upload_in_progress
                and not window.operation_panel.retry_btn.isHidden()
            ))
            self.assertEqual(window.operation_panel.files_table.item(0, 1).text(), 'Ошибка')
            self.assertIn('связь потеряна',
                          window.operation_panel.files_table.item(0, 2).text())
            window.operation_panel.retry_btn.click()
            self.assertTrue(self._wait(
                lambda: not ops._upload_in_progress
                and window.operation_panel.files_table.item(0, 1).text() == 'Готово'
            ))
        self.assertEqual(len(window.client.created), 2)
        self.assertEqual(window.operation_panel.files_table.item(0, 2).text(), '')

    def test_replace_rollback_reported_in_panel(self):
        window = HostWindow(ReplaceFlakyClient())
        ops = PBIRSOperations(window)
        report = {'Id': 'old-1', 'Name': 'Sales', 'ReportType': 'PowerBIReports',
                  'Path': '/F/Sales'}
        ops._start_upload_worker([self.pbix], '/F', replace_report=report)
        self.assertTrue(self._wait(lambda: not ops._upload_in_progress))
        error_text = window.operation_panel.files_table.item(0, 2).text()
        self.assertIn('восстановлен', error_text)
        self.assertTrue(window.client.downloaded)
        self.assertEqual(len(window.client.uploaded), 2)
        self.assertTrue(os.path.isfile(window.client.uploaded[1][1]))
        self.assertFalse(window.operation_panel.retry_btn.isHidden())

    def test_move_connection_loss_and_audit(self):
        window = HostWindow(FakeClient())
        ops = PBIRSOperations(window)
        report = {'Id': 'rep-1', 'Name': 'Sales', 'ReportType': 'PowerBIReports',
                  'Path': '/F/Sales'}
        window.client.update_report = mock.Mock(
            side_effect=ConnectionError('сервер недоступен')
        )
        with mock.patch('src.operations.pbirs_operations.QInputDialog.getItem',
                        return_value=('/', True)), \
                mock.patch('src.operations.pbirs_operations.QMessageBox.warning') as warn:
            ops.move_pbirs_report(report)
        self.assertTrue(warn.called)
        self.assertEqual(audit.list_operations(1)[0]['result'], 'ошибка')
        window.client.update_report = mock.Mock()
        with mock.patch('src.operations.pbirs_operations.QInputDialog.getItem',
                        return_value=('/', True)):
            ops.move_pbirs_report(report)
        window.client.update_report.assert_called_once()
        self.assertEqual(audit.list_operations(1)[0]['action'], 'Перенос отчёта')
        self.assertEqual(audit.list_operations(1)[0]['result'], 'ok')


if __name__ == '__main__':
    unittest.main()
