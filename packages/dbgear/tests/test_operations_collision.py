"""Schema name collisions must be reported before the database is changed.

The database connection and every dbio module are replaced by mocks.
"""
import types
import unittest
from unittest import mock

from dbgear import operations
from dbgear.models.exceptions import DBGearEntityExistsError
from dbgear.models.mapping import Mapping
from dbgear.models.schema import Schema, SchemaManager
from dbgear.models.table import Table

DBIO_MODULES = ('database', 'table', 'view', 'trigger', 'procedure')


class TestCollisionBeforeDatabaseChange(unittest.TestCase):

    def setUp(self):
        mapping = Mapping(
            folder='.', environ='dev', name='base', description='test', schemas=['first', 'second'])
        schemas = SchemaManager(schemas={
            name: Schema(name=name, tables={'dup': Table(table_name='dup', display_name=name)})
            for name in ('first', 'second')
        })
        environ = types.SimpleNamespace(deployments={'local': 'url'}, databases=[mapping], schemas=None, settings={})
        self.project = types.SimpleNamespace(envs={'dev': environ}, schemas=schemas)

        self.engine = self._patch('engine')
        self.dbio = [self._patch(name) for name in DBIO_MODULES]

    def _patch(self, name: str):
        patcher = mock.patch.object(operations, name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def assert_database_untouched(self):
        for module in self.dbio:
            self.assertEqual(module.mock_calls, [])
        self.engine.execute.assert_not_called()
        self.engine.commit.assert_not_called()

    def test_apply(self):
        for options in ({'all': 'drop', 'target': None}, {'all': None, 'target': 'dup'}):
            with self.subTest(**options):
                with self.assertRaises(DBGearEntityExistsError):
                    operations.apply(self.project, 'dev', None, deploy='local', **options)
                self.assert_database_untouched()

    def test_apply_index_only(self):
        with self.assertRaises(DBGearEntityExistsError):
            operations.apply(self.project, 'dev', None, 'dup', None, 'local', index_only=True)
        self.assert_database_untouched()

    def test_reset_all(self):
        op = operations.Operation(self.project, 'dev', None, 'local')
        with self.assertRaises(DBGearEntityExistsError):
            op.reset_all()
        self.assert_database_untouched()


if __name__ == "__main__":
    unittest.main()
