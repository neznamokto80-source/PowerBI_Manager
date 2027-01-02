"""Тесты вкладки документации: имя HTML-файла и генерация с точным именем."""

import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from src.docgen.fsd import generate_fsd
from src.docgen import generator
from src.ui.documentation_tab import (
    default_html_filename, sanitize_html_filename,
)


class _FakeResult:
    source_path = ''
    title = 'Sales'
    warnings = []

    def counters(self):
        return {'tables': 1, 'columns': 2, 'measures': 3, 'relationships': 0,
                'pages': 1, 'visuals': 1}


class DocumentationHelpersTest(unittest.TestCase):
    def test_sanitize_html_filename(self):
        self.assertEqual(sanitize_html_filename('Мой отчёт.html'), 'Мой отчёт.html')
        self.assertEqual(sanitize_html_filename('C:/tmp/Отчёт'), 'Отчёт.html')
        self.assertEqual(sanitize_html_filename('a:b*c?'), 'a b c.html')
        self.assertEqual(sanitize_html_filename('...'), 'FSD_report.html')

    def test_default_html_filename_has_timestamp(self):
        name = default_html_filename('Аналитика продаж', datetime(2027, 1, 2, 7, 5, 9))
        self.assertEqual(name, 'FSD_Аналитика продаж_20270102_070509.html')
        name = default_html_filename('C:/tmp/Sales.pbix',
                                     datetime(2027, 1, 2, 7, 5, 9))
        self.assertEqual(name, 'FSD_Sales_20270102_070509.html')

    def test_generate_fsd_custom_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, 'source.pbit')
            with open(source, 'wb') as handle:
                handle.write(b'x')
            with mock.patch('src.docgen.fsd.analyze', return_value=_FakeResult()), \
                    mock.patch('src.docgen.fsd.build_html', return_value='<html></html>'):
                result = generate_fsd(
                    source, output_dir=tmp, basename='Sales',
                    output_filename='Документация продаж.html',
                )
            expected = os.path.join(tmp, 'Документация продаж.html')
            self.assertEqual(result['html_path'], expected)
            self.assertTrue(os.path.isfile(expected))

    def test_generate_fsd_auto_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, 'source.pbit')
            with open(source, 'wb') as handle:
                handle.write(b'x')
            with mock.patch('src.docgen.fsd.analyze', return_value=_FakeResult()), \
                    mock.patch('src.docgen.fsd.build_html', return_value='<html></html>'):
                result = generate_fsd(source, output_dir=tmp, basename='Sales')
            name = os.path.basename(result['html_path'])
            self.assertTrue(name.startswith('FSD_Sales_'))
            self.assertTrue(name.endswith('.html'))

    def test_generator_passes_output_filename(self):
        with mock.patch.object(generator, 'generate_fsd', return_value={'ok': True}) as fsd:
            generator.generate_documentation(
                'report.pbit', output_dir='out', basename='Sales',
                output_filename='doc.html',
            )
        self.assertEqual(fsd.call_args.kwargs['output_filename'], 'doc.html')


if __name__ == '__main__':
    unittest.main()
