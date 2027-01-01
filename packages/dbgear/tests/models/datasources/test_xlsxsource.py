import datetime
import os
import tempfile
import unittest

try:
    import openpyxl
except ImportError:
    openpyxl = None

# xlsxsource はモジュール先頭で openpyxl を読み込むため、有無を確かめてから読み込む
if openpyxl is not None:
    from dbgear.models.datasources.xlsxsource import DataSource


@unittest.skipIf(openpyxl is None, 'openpyxl is not installed')
class TestXlsxDataSource(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def _create_source(self):
        return DataSource(
            folder=self.temp_dir.name,
            data_path='test.xlsx',
            table_name='items',
            header_row=1,
            start_row=2)

    def _load(self, headers, *rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'items'
        ws.append(headers)
        for row in rows:
            ws.append(row)
        wb.save(os.path.join(self.temp_dir.name, 'test.xlsx'))
        wb.close()

        source = self._create_source()
        source.load()
        return source.data

    def test_load_keeps_numeric_looking_strings(self):
        data = self._load(['code', 'number', 'price'], [' 007 ', '123', '1.20'])

        self.assertEqual(data, [{'code': '007', 'number': '123', 'price': '1.20'}])

    def test_load_nested_values_keep_cell_types(self):
        data = self._load(['attr.text', 'attr.number'], ['1', 1])

        self.assertEqual(data, [{'attr': {'text': '1', 'number': 1}}])
        self.assertIs(type(data[0]['attr']['text']), str)
        self.assertIs(type(data[0]['attr']['number']), int)

    def test_load_numbers_and_dates(self):
        date = datetime.date(2026, 1, 2)
        timestamp = datetime.datetime(2026, 1, 2, 3, 4, 5)

        row = self._load(['int', 'float', 'date', 'timestamp'], [2, 2.5, date, timestamp])[0]

        self.assertIs(type(row['int']), int)
        self.assertEqual(row['int'], 2)
        self.assertIs(type(row['float']), float)
        self.assertEqual(row['float'], 2.5)
        # openpyxl は日付セルを datetime として読み戻す
        self.assertEqual(row['date'], '2026-01-02T00:00:00')
        self.assertEqual(row['timestamp'], timestamp.isoformat())

    def test_convert_numbers_and_dates(self):
        source = self._create_source()

        for value in (2, 2.0):
            converted = source._convert_cell_value(value)
            self.assertIs(type(converted), int)
            self.assertEqual(converted, 2)
        converted = source._convert_cell_value(2.5)
        self.assertIs(type(converted), float)
        self.assertEqual(converted, 2.5)
        for value in (datetime.date(2026, 1, 2), datetime.datetime(2026, 1, 2, 3, 4, 5)):
            self.assertEqual(source._convert_cell_value(value), value.isoformat())

    def test_load_null_values(self):
        # 行全体が空だと読み飛ばされるので、id 列を置く
        data = self._load(
            ['id', 'empty', 'blank', 'spaces', 'null', 'none'],
            [1, None, '', '   ', 'NULL', 'None'])

        self.assertEqual(
            data,
            [{'id': 1, 'empty': None, 'blank': None, 'spaces': None, 'null': None, 'none': 'None'}])

    def test_convert_null_values(self):
        source = self._create_source()

        for value in (None, '', '   ', 'NULL', ' null '):
            with self.subTest(value=value):
                self.assertIsNone(source._convert_cell_value(value))
        self.assertEqual(source._convert_cell_value('None'), 'None')

    def test_convert_special_values(self):
        source = self._create_source()
        cases = {
            ' now() ': 'NOW()',
            'NOW()': 'NOW()',
            'Current_Timestamp': 'NOW()',
            ' CURRENT_TIMESTAMP ': 'NOW()',
            'system': 'SYSTEM',
            ' SYSTEM ': 'SYSTEM',
            'Current_User': 'SYSTEM',
            ' CURRENT_USER ': 'SYSTEM',
        }

        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(source._convert_cell_value(value), expected)


if __name__ == '__main__':
    unittest.main()
