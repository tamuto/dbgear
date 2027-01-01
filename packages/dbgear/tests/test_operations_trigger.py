"""Triggers of a table must be created once, right after the table is created or recreated.

The database connection and every dbio module are replaced by mocks.
"""
import types
import unittest
from unittest import mock

from dbgear import operations

DBIO_MODULES = ('database', 'table', 'view', 'trigger', 'procedure')


def _table(name):
    return types.SimpleNamespace(table_name=name, indexes=[])


def _trigger(name, table_name):
    return types.SimpleNamespace(trigger_name=name, table_name=table_name, timing='BEFORE')


class TestAssociatedTriggers(unittest.TestCase):

    def setUp(self):
        # 呼び出し順をモジュールをまたいで確かめるため、1つの親にまとめる。
        self.calls = mock.Mock()
        for name in ('engine', *DBIO_MODULES):
            patcher = mock.patch.object(operations, name, getattr(self.calls, name))
            patcher.start()
            self.addCleanup(patcher.stop)

        self.users = _table('users')
        self.logs = _table('logs')
        self.users_bi = _trigger('users_bi', 'users')
        self.users_au = _trigger('users_au', 'users')
        self.logs_bi = _trigger('logs_bi', 'logs')
        schema = types.SimpleNamespace(
            tables=[self.users, self.logs], views=[], procedures=[],
            triggers=[self.users_bi, self.users_au, self.logs_bi])
        mapping = types.SimpleNamespace(
            instance_name='db', charset=None, collation=None, datamodel_files=[],
            build_schema=lambda *_: schema)
        environ = types.SimpleNamespace(deployments={'local': 'url'}, databases=[mapping], schemas=None, settings={})
        self.project = types.SimpleNamespace(envs={'dev': environ}, schemas=None)

    def apply(self, existing_tables=(), existing_triggers=(), all=None, target=None):
        self.calls.table.is_exist.side_effect = lambda conn, env, tbl: tbl.table_name in existing_tables
        self.calls.trigger.is_exist.side_effect = lambda conn, env, tr: tr.trigger_name in existing_triggers
        operations.apply(self.project, 'dev', None, target, all, 'local', backup_key='key')

    def changes(self):
        """Table and trigger operations in the order they were called."""
        result = []
        for name, args, _ in self.calls.mock_calls:
            module, _, function = name.partition('.')
            if module not in ('table', 'trigger') or function == 'is_exist':
                continue
            entity = args[2]
            result.append((f'{module}.{function}', getattr(entity, 'trigger_name', None) or entity.table_name))
        return result

    def checked_triggers(self):
        return [c.args[2].trigger_name for c in self.calls.trigger.is_exist.call_args_list]

    def test_new_table_by_target(self):
        self.apply(target='users')

        self.assertEqual(self.changes(), [
            ('table.create', 'users'),
            ('trigger.create', 'users_bi'),
            ('trigger.create', 'users_au'),
        ])
        self.assertEqual(self.checked_triggers(), ['users_bi', 'users_au'])

    def test_existing_table_by_target(self):
        self.apply(existing_tables={'users'}, existing_triggers={'users_bi', 'users_au'}, target='users')

        self.assertEqual(self.changes(), [
            ('table.backup', 'users'),
            ('table.drop', 'users'),
            ('table.create', 'users'),
            ('trigger.drop', 'users_bi'),
            ('trigger.create', 'users_bi'),
            ('trigger.drop', 'users_au'),
            ('trigger.create', 'users_au'),
        ])

    def test_new_and_existing_tables_by_delta(self):
        self.apply(existing_tables={'logs'}, existing_triggers={'logs_bi'}, all='delta')

        self.assertEqual(self.changes(), [
            ('table.create', 'users'),
            ('trigger.create', 'users_bi'),
            ('trigger.create', 'users_au'),
            ('table.backup', 'logs'),
            ('table.drop', 'logs'),
            ('table.create', 'logs'),
            ('trigger.drop', 'logs_bi'),
            ('trigger.create', 'logs_bi'),
        ])
        # 後段のトリガーのループは、存在確認からやり直さない。
        self.assertEqual(self.checked_triggers(), ['users_bi', 'users_au', 'logs_bi'])


if __name__ == "__main__":
    unittest.main()
