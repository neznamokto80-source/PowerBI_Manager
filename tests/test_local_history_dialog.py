"""Тесты окна локальной истории (offscreen Qt, без сети)."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication  # noqa: E402

from src.ui.local_history_dialog import LocalHistoryDialog  # noqa: E402
from src.utils.refresh_history import RefreshHistory  # noqa: E402


class LocalHistoryDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.history = RefreshHistory(':memory:')
        self.history.add('service', 'Sales Daily', 'Completed',
                         duration_sec=5.0, finished_at='2026-01-10 10:00:00')
        self.history.add('server', 'Finance', 'Failed',
                         finished_at='2026-01-20 10:00:00',
                         error_reason='Таймаут источника')

    def tearDown(self):
        self.history.close()

    def test_reload_and_filters(self):
        dialog = LocalHistoryDialog(None, self.history)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertIn('Записей: 2', dialog.count_label.text())
        self.assertIn('всего в истории: 2', dialog.count_label.text())

        dialog.name_edit.setText('sales')
        dialog.reload()
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 2).text(), 'Sales Daily')

        dialog.name_edit.setText('')
        dialog.status_edit.setText('Failed')
        dialog.reload()
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 2).text(), 'Finance')

        self.assertEqual(dialog.table.item(0, 5).text(), 'Таймаут источника')
        status_tip = dialog.table.item(0, 3).toolTip()
        self.assertIn('Причина: Таймаут источника', status_tip)

        dialog.status_edit.setText('')
        dialog.date_from_cb.setChecked(True)
        dialog.date_from_edit.setDate(dialog.date_from_edit.date().fromString(
            '2026-01-15', 'yyyy-MM-dd'))
        dialog.reload()
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 2).text(), 'Finance')


if __name__ == '__main__':
    unittest.main()
