"""Тесты наблюдения за обновлением (offscreen Qt)."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('POWERBIMANAGER_NO_UPDATE_CHECK', '1')

from PyQt5.QtWidgets import QApplication  # noqa: E402

from src.ui.main_window import PowerBIMonitorUI  # noqa: E402
from src.utils.refresh_history import RefreshHistory  # noqa: E402


class RefreshWatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = PowerBIMonitorUI()
        self.window.save_column_widths = lambda: None
        self.window._refresh_history = RefreshHistory(':memory:')
        self.window.current_mode = 'service'
        self.window.refresh_result_popup_enabled = True
        self.window.auto_refresh_on_refresh_enabled = True

    def tearDown(self):
        if self.window._refresh_result_dialog is not None:
            self.window._refresh_result_dialog.close()
        self.window._refresh_watch_items = []
        self.window.update_timer.stop()
        self.window.auto_refresh_enabled = False
        self.window.close()

    def test_pending_words(self):
        self.assertTrue(self.window._is_refresh_pending('InProgress'))
        self.assertTrue(self.window._is_refresh_pending('in progress'))
        self.assertTrue(self.window._is_refresh_pending('Unknown'))
        self.assertTrue(self.window._is_refresh_pending('Refreshing'))
        self.assertFalse(self.window._is_refresh_pending('Completed'))
        self.assertFalse(self.window._is_refresh_pending('Failed'))

    def test_start_deduplicates_and_starts_timer(self):
        self.window.start_refresh_watch([
            {'id': 'a', 'name': 'A'},
            {'id': 'a', 'name': 'A'},
            {'id': 'b'},
            {'name': 'no id'},
        ])
        self.assertEqual([i['id'] for i in self.window._refresh_watch_items], ['a', 'b'])
        self.assertEqual(self.window._refresh_watch_items[1]['name'], 'b')
        self.assertTrue(self.window.auto_refresh_enabled)
        self.assertTrue(self.window.update_timer.isActive())
        self.assertEqual(self.window.update_timer.interval(), 30000)

    def test_completion_stops_timer_and_records_history(self):
        self.window.datasets = [
            {'id': 'a', 'status': 'InProgress'},
            {'id': 'b', 'status': 'Completed'},
        ]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}, {'id': 'b', 'name': 'B'}])
        self.window.check_refresh_watch()
        self.assertEqual([i['id'] for i in self.window._refresh_watch_items], ['a'])
        completed = self.window._refresh_watch_completed
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]['name'], 'B')
        self.assertEqual(completed[0]['status'], 'Completed')
        self.assertIsNone(self.window._refresh_result_dialog)

        self.window.datasets[0]['status'] = 'Completed'
        self.window.check_refresh_watch()
        self.assertEqual(self.window._refresh_watch_items, [])
        self.assertEqual(self.window._refresh_watch_completed, [])
        self.assertFalse(self.window.auto_refresh_enabled)
        self.assertFalse(self.window.update_timer.isActive())
        self.assertIsNotNone(self.window._refresh_result_dialog)
        rows = self.window._refresh_history.recent()
        self.assertEqual([r['name'] for r in rows], ['A', 'B'])
        self.assertTrue(all(r['status'] == 'Completed' for r in rows))

    def test_failed_reason_and_duration_in_popup_and_history(self):
        error_json = (
            '{"code":"ModelRefreshFailed",'
            '"message":"Соединение с источником потеряно"}'
        )
        self.window.datasets = [{
            'id': 'a', 'status': 'Failed',
            'last_refresh': {
                'status': 'Failed',
                'startTime': '2026-01-10T10:00:00Z',
                'endTime': '2026-01-10T10:01:05Z',
                'serviceExceptionJson': error_json,
            },
        }]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}])
        self.window.check_refresh_watch()
        dialog = self.window._refresh_result_dialog
        self.assertIsNotNone(dialog)
        text = dialog.plain_text()
        self.assertIn('Failed', text)
        self.assertIn('Соединение с источником потеряно', text)
        self.assertIn('Время работы: 1 мин 5 с', text)
        self.assertIn('Соединение с источником потеряно', dialog.body_label.toolTip())
        rows = self.window._refresh_history.recent()
        self.assertEqual(len(rows), 1)
        self.assertIn('Соединение с источником потеряно', rows[0]['error_reason'])
        self.assertEqual(rows[0]['status'], 'Failed')
        self.assertEqual(rows[0]['duration_sec'], 65.0)

    def test_popup_disabled_no_dialog(self):
        self.window.refresh_result_popup_enabled = False
        self.window.datasets = [{'id': 'a', 'status': 'Failed'}]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}])
        self.window.check_refresh_watch()
        self.assertIsNone(self.window._refresh_result_dialog)
        self.assertEqual(self.window._refresh_history.count(), 1)

    def test_auto_refresh_setting_off(self):
        self.window.auto_refresh_on_refresh_enabled = False
        self.window.datasets = [{'id': 'a', 'status': 'InProgress'}]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}])
        self.assertFalse(self.window.auto_refresh_enabled)
        self.assertFalse(self.window.update_timer.isActive())

    def test_mode_switch_cancels_watch(self):
        self.window.datasets = [{'id': 'a', 'status': 'InProgress'}]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}])
        self.window._reset_backend_for_mode_switch('server')
        self.assertEqual(self.window._refresh_watch_items, [])
        self.assertFalse(self.window.auto_refresh_enabled)

    def test_progress_panel_shows_watch_and_cancel(self):
        self.window.datasets = [{'id': 'a', 'status': 'InProgress'}]
        self.window.start_refresh_watch([{'id': 'a', 'name': 'A'}])
        text = self.window.task_progress_label.text()
        self.assertIn('Обновление: 0 из 1', text)
        self.assertIn('прошло', text)
        self.window.cancel_current_task()
        self.assertEqual(self.window._refresh_watch_items, [])
        self.assertEqual(self.window.task_progress_label.text(), '')

    def test_background_refresh_updates_datasets(self):
        import time as _time

        class FakeClient:
            def clear_cache(self):
                pass

            def get_datasets_in_workspace(self, workspace_id):
                return [{'id': 'd1', 'name': 'Dataset', 'status': 'Completed'}]

        self.window.current_workspace = 'ws1'
        self.window.client = FakeClient()
        self.window.integration = None
        self.window.data_loading_methods.refresh_data()
        worker = self.window.data_loading_methods._refresh_worker
        self.assertIsNotNone(worker)
        self.assertTrue(worker.wait(5000))
        deadline = _time.time() + 5
        while _time.time() < deadline and not self.window.datasets:
            self.app.processEvents()
            _time.sleep(0.01)
        self.assertEqual([d['id'] for d in self.window.datasets], ['d1'])
        self.assertIsNone(self.window.data_loading_methods._refresh_worker)
        # Полоса новой версии создаётся внутри окна
        self.window._show_update_banner('v9.9.9', 'https://example.test/release')
        self.assertIn('v9.9.9', self.window._update_banner.label.text())
        self.assertEqual(self.window._update_banner.download_btn.text(), 'Скачать')


if __name__ == '__main__':
    unittest.main()
