"""Тесты журнала отправок уведомлений."""

import os
import tempfile
import unittest

from src.utils import notify_history


class NotifyHistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp_dir.name, 'notify_history.json')
        self._orig_path = notify_history.history_path
        notify_history.history_path = lambda: self.path

    def tearDown(self):
        notify_history.history_path = self._orig_path
        self.tmp_dir.cleanup()

    def test_empty_when_no_file(self):
        self.assertEqual(notify_history.load_history(), [])

    def test_entries_newest_first(self):
        notify_history.add_entry('По расписанию', 'telegram', False, 'таймаут сети')
        notify_history.add_entry('Ручная отправка', 'email', True, 'отправлено')
        entries = notify_history.load_history()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]['kind'], 'Ручная отправка')
        self.assertEqual(entries[0]['channel'], 'email')
        self.assertTrue(entries[0]['ok'])
        self.assertEqual(entries[0]['status'], 'отправлено')
        self.assertEqual(entries[1]['kind'], 'По расписанию')
        self.assertFalse(entries[1]['ok'])
        self.assertEqual(entries[1]['status'], 'таймаут сети')
        self.assertRegex(entries[0]['time'], r'^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$')

    def test_long_status_is_trimmed(self):
        notify_history.add_entry('Вручную', 'email', False, 'x' * 1000)
        status = notify_history.load_history()[0]['status']
        self.assertLessEqual(len(status), notify_history.MAX_STATUS_LEN + 3)

    def test_clear_history(self):
        notify_history.add_entry('Вручную', 'telegram', True, 'отправлено')
        notify_history.clear_history()
        self.assertEqual(notify_history.load_history(), [])


if __name__ == '__main__':
    unittest.main()
