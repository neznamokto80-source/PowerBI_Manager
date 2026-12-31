"""Тесты маскирования секретов, диагностики и записи Excel."""

import os
import tempfile
import unittest
import zipfile

from src.utils.diagnostics import collect_diagnostics
from src.utils.log_mask import SecretMaskFilter, mask_settings, mask_text
from src.utils.xlsx_writer import write_xlsx


class MaskTest(unittest.TestCase):
    def test_mask_text(self):
        self.assertEqual(mask_text('dpapi:AbCd+/='), 'dpapi:***')
        self.assertIn('Bearer ***', mask_text('Authorization: Bearer abc.def-123'))
        self.assertNotIn('AAEsecret', mask_text('bot token 123456789:AAEsecretTokenValue123'))
        masked = mask_text('{"password": "p@ss", "bot_token": "abc"}')
        self.assertNotIn('p@ss', masked)
        self.assertNotIn('"abc"', masked)

    def test_mask_settings(self):
        data = {
            'theme': 'T',
            'telegram': {'bot_token': 'abc', 'chat_id': '1'},
            'email': {'password': 'secret', 'smtp_host': 'srv'},
        }
        result = mask_settings(data)
        self.assertEqual(result['telegram']['bot_token'], '***')
        self.assertEqual(result['email']['password'], '***')
        self.assertEqual(result['email']['smtp_host'], 'srv')
        self.assertEqual(data['email']['password'], 'secret')

    def test_log_filter(self):
        import logging
        record = logging.LogRecord('x', logging.INFO, __file__, 1,
                                   'url %s', ('https://x?token=abc',), None)
        SecretMaskFilter().filter(record)
        self.assertNotIn('abc', record.getMessage())


class DiagnosticsTest(unittest.TestCase):
    def test_collect_diagnostics_hides_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, 'app.log')
            with open(log_path, 'w', encoding='utf-8') as handle:
                handle.write('Authorization: Bearer supersecret\nok line\n')
            text = collect_diagnostics(
                '9.9.9',
                {'telegram': {'bot_token': 'TOKEN123'}, 'theme': 'Dark'},
                log_path=log_path,
            )
        self.assertIn('PowerBIManager 9.9.9', text)
        self.assertNotIn('TOKEN123', text)
        self.assertNotIn('supersecret', text)
        self.assertIn('ok line', text)


class XlsxWriterTest(unittest.TestCase):
    def test_write_xlsx(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'book.xlsx')
            count = write_xlsx(path, ['Имя', 'Число'], [['Датасет A', 12.5], ['Б', 1]])
            self.assertEqual(count, 2)
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                sheet = archive.read('xl/worksheets/sheet1.xml').decode('utf-8')
        self.assertIn('xl/workbook.xml', names)
        self.assertIn('Датасет A', sheet)
        self.assertIn('12.5', sheet)


if __name__ == '__main__':
    unittest.main()
