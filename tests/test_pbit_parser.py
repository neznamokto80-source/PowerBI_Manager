"""Тесты разбора PBIX/PBIT на синтетических архивах (без сети и Desktop)."""

import json
import os
import tempfile
import unittest
import zipfile

from src.docgen import parser as docgen_parser
from src.utils import pbix_to_pbit

MODEL = {
    "name": "Model",
    "compatibilityLevel": 1550,
    "model": {
        "name": "Model",
        "tables": [
            {
                "name": "Sales",
                "columns": [
                    {"name": "Amount", "dataType": "double"},
                    {"name": "Date", "dataType": "dateTime"},
                ],
                "measures": [
                    {"name": "Total Amount", "expression": "SUM('Sales'[Amount])"},
                ],
            },
            {
                "name": "Dates",
                "columns": [{"name": "Date", "dataType": "dateTime"}],
            },
        ],
        "relationships": [
            {
                "fromTable": "Sales", "fromColumn": "Date",
                "toTable": "Dates", "toColumn": "Date",
            }
        ],
    },
}
LAYOUT = {
    "sections": [
        {
            "displayName": "Страница 1",
            "name": "page1",
            "visualContainers": [],
        }
    ]
}


def make_zip(path, files):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            if isinstance(content, str):
                content = content.encode('utf-8')
            archive.writestr(name, content)


class PbitParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_parse_pbit_utf8(self):
        path = self._path('report.pbit')
        make_zip(path, {
            'DataModelSchema': json.dumps(MODEL, ensure_ascii=False),
            'Report/Layout': json.dumps(LAYOUT, ensure_ascii=False),
        })
        doc = pbix_to_pbit.parse_pbit(path)
        table_names = [t.get('name') for t in doc.tables]
        self.assertIn('Sales', table_names)
        measure_names = [m.get('name') for m in doc.measures]
        self.assertIn('Total Amount', measure_names)
        self.assertEqual(len(doc.pages), 1)

    def test_parse_pbit_utf16(self):
        path = self._path('report_utf16.pbit')
        make_zip(path, {
            'DataModelSchema': json.dumps(MODEL).encode('utf-16'),
            'Report/Layout': json.dumps(LAYOUT).encode('utf-16-le'),
        })
        doc = docgen_parser.parse_pbit(path)
        self.assertGreaterEqual(doc.stats['tables'], 2)
        self.assertEqual(doc.stats['pages'], 1)

    def test_pbix_binary_model_raises(self):
        path = self._path('binary.pbix')
        make_zip(path, {'DataModel': b'\x00\x01binary'})
        with self.assertRaises(pbix_to_pbit.PbitParseError):
            pbix_to_pbit.parse_pbit(path)

    def test_missing_datamodel_schema_raises(self):
        path = self._path('empty.pbit')
        make_zip(path, {'Report/Layout': json.dumps(LAYOUT)})
        with self.assertRaises(pbix_to_pbit.PbitParseError):
            pbix_to_pbit.parse_pbit(path)

    def test_missing_file_raises(self):
        with self.assertRaises(pbix_to_pbit.PbitParseError):
            pbix_to_pbit.parse_pbit(self._path('nope.pbit'))

    def test_convert_pbix_to_pbit(self):
        src = self._path('source.pbix')
        dst = self._path('out.pbit')
        make_zip(src, {
            'DataModelSchema': json.dumps(MODEL),
            'Report/Layout': json.dumps(LAYOUT),
        })
        result = pbix_to_pbit.convert_pbix_to_pbit(src, dst)
        self.assertTrue(os.path.isfile(result))
        with zipfile.ZipFile(result) as archive:
            names = archive.namelist()
        self.assertTrue(any('DataModelSchema' in n for n in names))
        doc = pbix_to_pbit.parse_pbit(result)
        self.assertTrue(any(t.get('name') == 'Sales' for t in doc.tables))

    def test_decode_json_bytes_utf16(self):
        raw = '{"a": 1}'.encode('utf-16')
        self.assertEqual(pbix_to_pbit._decode_json_bytes(raw), {'a': 1})


if __name__ == '__main__':
    unittest.main()
