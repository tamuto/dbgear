"""Initial data is inserted row by row as written.

Only a string whose whole value looks like a function call is embedded in the
SQL. A missing value is left to the database when the column allows it.
"""
import unittest
from unittest import mock

from sqlalchemy import text

from dbgear.dbio import engine
from dbgear.dbio import table
from dbgear.models.column import Column
from dbgear.models.column_type import ColumnType
from dbgear.models.table import Table


def _column(name, **options):
    options.setdefault('nullable', True)
    return Column(
        column_name=name, display_name=name,
        column_type=ColumnType(column_type='TEXT', base_type='TEXT'), **options)


def _table(*columns):
    return Table(table_name='t', display_name='t', columns=list(columns))


def _insert(target, items):
    """Insert and return (SQL, params) of each execution, and the connection."""
    conn = mock.Mock()
    table.insert(conn, 'db', target, items)
    calls = [(' '.join(c.args[0].text.split()), c.args[1]) for c in conn.execute.call_args_list]
    return calls, conn


def _sql(columns, values):
    return f'INSERT INTO db.t ({columns}) VALUES ({values})'


class TestFunctionJudgement(unittest.TestCase):

    def test_other_strings_are_bound_as_they_are(self):
        values = (
            '株式会社(仮)', 'NOW(', 'NOW)', 'NOW() ', 'NOW()\n', ' NOW()', 'NOW ()', 'see NOW()',
            '1ABS(1)', '(1)', 'CONCAT(1,\n2)', "x'); DROP TABLE t; --(")
        for value in values:
            with self.subTest(value=value):
                calls, _ = _insert(_table(_column('a')), [{'a': value}])
                self.assertEqual(calls, [(_sql('`a`', ':a'), [{'a': value}])])

    def test_function_shaped_strings_are_embedded(self):
        for value in ('NOW()', '_f(1)', 'abc(def)', "CONCAT(LOWER('A'), '(x)')"):
            with self.subTest(value=value):
                calls, _ = _insert(_table(_column('a')), [{'a': value}])
                self.assertEqual([sql for sql, _ in calls], [_sql('`a`', value)])

    def test_each_row_and_column_is_judged(self):
        rows = [{'a': 'x', 'b': 'NOW()'}, {'a': 'NOW()', 'b': 'y'}, {'a': 'abc(def)', 'b': '株式会社(仮)'}]
        target = _table(_column('a'), _column('b'))
        for items in (rows, rows[::-1]):
            with self.subTest(first=items[0]):
                expected = {
                    'x': _sql('`a`, `b`', ':a, NOW()'),
                    'NOW()': _sql('`a`, `b`', 'NOW(), :b'),
                    'abc(def)': _sql('`a`, `b`', 'abc(def), :b'),
                }
                calls, _ = _insert(target, items)
                self.assertEqual(calls, [(expected[item['a']], [item]) for item in items])

    def test_dict_is_bound_as_json(self):
        calls, _ = _insert(_table(_column('a')), [{'a': {'k': 'f()'}}])
        self.assertEqual(calls, [(_sql('`a`', ':a'), [{'a': '{"k": "f()"}'}])])


class TestSegments(unittest.TestCase):

    def test_consecutive_rows_of_the_same_sql_are_executed_together(self):
        a = [{'a': 1}, {'a': 2}]
        b = [{'a': 'NOW()'}]
        calls, conn = _insert(_table(_column('a')), a + b + [{'a': 3}])
        self.assertEqual(calls, [
            (_sql('`a`', ':a'), a),
            (_sql('`a`', 'NOW()'), b),
            (_sql('`a`', ':a'), [{'a': 3}]),
        ])
        self.assertEqual([name for name, _, _ in conn.method_calls], ['execute'] * 3 + ['commit'])

    def test_different_arguments_split_the_segment(self):
        calls, _ = _insert(_table(_column('a')), [{'a': 'ABS(1)'}, {'a': 'ABS(2)'}])
        self.assertEqual([sql for sql, _ in calls], [_sql('`a`', 'ABS(1)'), _sql('`a`', 'ABS(2)')])

    def test_columns_follow_the_schema_order(self):
        calls, _ = _insert(_table(_column('a'), _column('b')), [{'b': 1, 'a': 2}, {'a': 3, 'b': 4}])
        self.assertEqual(calls, [(_sql('`a`, `b`', ':a, :b'), [{'b': 1, 'a': 2}, {'a': 3, 'b': 4}])])


class TestMissingValues(unittest.TestCase):

    def test_column_is_left_out_of_the_rows_without_it(self):
        options = (
            {'nullable': True},
            {'nullable': False, 'default_value': '0'},
            {'nullable': False, 'default_value': "''"},
            {'nullable': False, 'auto_increment': True},
        )
        for option in options:
            with self.subTest(**option):
                target = _table(_column('a', **option), _column('b'))
                calls, _ = _insert(target, [{'a': 1, 'b': 2}, {'b': 3}, {'a': 4, 'b': 5}])
                self.assertEqual(calls, [
                    (_sql('`a`, `b`', ':a, :b'), [{'a': 1, 'b': 2}]),
                    (_sql('`b`', ':b'), [{'b': 3}]),
                    (_sql('`a`, `b`', ':a, :b'), [{'a': 4, 'b': 5}]),
                ])

    def test_rows_without_any_column_are_all_inserted(self):
        calls, _ = _insert(_table(_column('a')), [{}, {}, {}])
        self.assertEqual(calls, [(_sql('', ''), [{}, {}, {}])])

    def test_explicit_null_is_bound(self):
        target = _table(_column('a', nullable=False, default_value='0'))
        calls, _ = _insert(target, [{'a': None}])
        self.assertEqual(calls, [(_sql('`a`', ':a'), [{'a': None}])])

    def test_generated_column_is_never_required(self):
        target = _table(_column('a'), _column('v', nullable=False, expression='a + 1'))
        calls, _ = _insert(target, [{'a': 1}])
        self.assertEqual(calls, [(_sql('`a`', ':a'), [{'a': 1}])])

    def test_required_column_stops_before_the_first_execution(self):
        # 空の default_value は CREATE TABLE で DEFAULT にならないので、必須のまま。
        for default_value in (None, ''):
            target = _table(_column('a'), _column('req', nullable=False, default_value=default_value))
            for items, row in (([{'a': 1}], 1), ([{'req': 1}, {'req': 'NOW()'}, {'a': 1}], 3)):
                with self.subTest(default_value=default_value, row=row):
                    conn = mock.Mock()
                    with self.assertRaisesRegex(ValueError, f"'req' not found in item {row}\\."):
                        table.insert(conn, 'db', target, items)
                    self.assertEqual(conn.method_calls, [])


class TestTransaction(unittest.TestCase):

    ITEMS = [{'a': 1}, {'a': 'NOW()'}, {'a': 2}]

    def test_no_commit_when_a_later_segment_fails(self):
        conn = mock.Mock()
        conn.execute.side_effect = [None, RuntimeError('server')]
        with self.assertRaises(RuntimeError):
            table.insert(conn, 'db', _table(_column('a')), self.ITEMS)
        conn.commit.assert_not_called()

    def test_dryrun_prints_the_executed_statements_without_writing(self):
        target = _table(_column('a'))
        conn = mock.Mock()
        table.insert(conn, 'db', target, self.ITEMS)
        executed = []
        for c in conn.execute.call_args_list:
            executed += [c.args[0].text, f'-- params: {c.args[1]}']

        dry = mock.Mock()
        printed = []
        with mock.patch.object(engine, 'print', printed.append, create=True):
            table.insert(dry, 'db', target, self.ITEMS, dryrun=True)
        self.assertEqual(printed, executed)
        self.assertEqual(dry.method_calls, [])

    def test_no_items(self):
        conn = mock.Mock()
        with self.assertLogs(table.logger, 'WARNING'):
            table.insert(conn, 'db', _table(_column('a')), [])
        self.assertEqual(conn.method_calls, [])


class TestWithDatabase(unittest.TestCase):
    """Runs the statements through SQLAlchemy on SQLite, which also accepts backticks."""

    def test_every_row_is_inserted_in_order(self):
        target = _table(_column('id', nullable=False, auto_increment=True), _column('a'))
        conn = engine.get_connection('sqlite://')
        self.addCleanup(conn.close)
        conn.execute(text('CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, a TEXT)'))
        # 最初の区間は関数だけで、バインドする値が無い。
        items = [{'a': 'abs(-1)'}, {'a': 'abs(-1)'}, {'a': 'abs(-1)'}, {'a': '株式会社(仮)'}, {'a': None}]
        table.insert(conn, 'main', target, items)
        rows = conn.execute(text('SELECT id, a FROM t ORDER BY id')).fetchall()
        self.assertEqual(
            [tuple(row) for row in rows],
            [(1, '1'), (2, '1'), (3, '1'), (4, '株式会社(仮)'), (5, None)])


if __name__ == "__main__":
    unittest.main()
