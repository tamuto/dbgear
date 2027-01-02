"""Restore from a backup table must name the columns and leave generated ones out.

MySQL rejects a value for a generated column (error 3105).
"""
import unittest
from unittest import mock

from dbgear.dbio import engine
from dbgear.dbio import table
from dbgear.models.column import Column
from dbgear.models.column_type import ColumnType
from dbgear.models.table import Table

RESTORES = ((table.restore, 'INSERT IGNORE'), (table.restore_update, 'REPLACE'))


def _column(name, **options):
    return Column(
        column_name=name, display_name=name, nullable=True,
        column_type=ColumnType(column_type='INT', base_type='INT'), **options)


def _table(*columns):
    return Table(table_name='t', display_name='t', columns=list(columns))


class TestRestoreColumns(unittest.TestCase):

    def assert_sql(self, target, columns):
        """Both restore methods must execute, and print on dryrun, the SQL with these columns."""
        for restore, verb in RESTORES:
            expected = f'{verb} INTO db.t ({columns}) SELECT {columns} FROM db.bak_t_20270101'
            with self.subTest(verb):
                conn = mock.Mock()
                restore(conn, 'db', target, '20270101')
                executed = conn.execute.call_args.args[0].text
                self.assertEqual(' '.join(executed.split()), expected)

                printed = []
                with mock.patch.object(engine, 'print', printed.append, create=True):
                    restore(None, 'db', target, '20270101', dryrun=True)
                self.assertEqual(printed, [executed])

    def test_generated_columns_are_left_out(self):
        target = _table(
            _column('a'),
            _column('v', expression='a + 1'),
            _column('s', expression='a + 2', stored=True),
            _column('b'))
        self.assert_sql(target, '`a`, `b`')

    def test_all_columns_are_named_in_definition_order(self):
        target = _table(_column('b'), _column('a'), _column('c'))
        self.assert_sql(target, '`b`, `a`, `c`')


if __name__ == "__main__":
    unittest.main()
