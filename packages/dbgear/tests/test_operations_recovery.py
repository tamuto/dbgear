"""When `apply` fails after changing a database, it must log the backup key and how to restore.

A restore command may be shown only if running it is safe. The database server
is the in-memory one of test_operations_dryrun, failing on a chosen statement.
"""
import shlex
import sys
import unittest
from unittest import mock

from dbgear import main
from dbgear import operations
from dbgear.dbio import engine

from test_operations_dryrun import FakeServer
from test_operations_preflight import KEY, ProjectTestCase, _column

HEADER = 'apply failed after the database was changed. backup key: '
COMMAND = 'after fixing the cause, restore the table data with: '
ROWS = [{'id': 1, 'name': 'x'}]


class ServerError(Exception):
    pass


class FailingServer(FakeServer):
    """Fails when a statement starts with fail_on, or at the commit of the given number."""

    fail_on = None
    fail_on_commit = None

    def execute(self, clause, params=None):
        sql = ' '.join(clause.text.split())
        if self.fail_on and sql.startswith(self.fail_on):
            raise ServerError(sql)
        return super().execute(clause, params)

    def commit(self):
        super().commit()
        if self.commits == self.fail_on_commit:
            raise ServerError('commit')


class RecoveryTestCase(ProjectTestCase):

    def setUp(self):
        super().setUp()
        self.server = FailingServer()

    def add_database(self, name, *tables, **models):
        """Add a mapping whose tables already exist. models: table name -> sync_mode"""
        self.add_mapping(name)
        self.add_tables(name, *tables)
        for table, sync_mode in models.items():
            self.add_model(name, table, ROWS, sync_mode=sync_mode)

    def fail(self, fail_on=None, fail_on_commit=None, expected=ServerError, **options):
        """Run apply, which must fail, and return the logged errors."""
        self.server.fail_on = fail_on
        self.server.fail_on_commit = fail_on_commit
        options.setdefault('backup_key', KEY)
        with self.assertLogs(operations.logger, 'ERROR') as logs:
            operations.logger.error('start')
            with self.assertRaises(expected) as raised:
                self.apply(**options)
        self.error = raised.exception
        return [record.getMessage() for record in logs.records][1:]

    def assert_command(self, messages, *expected):
        """The messages must contain this command. --project is checked and removed."""
        commands = [m.removeprefix(COMMAND) for m in messages if m.startswith(COMMAND)]
        self.assertEqual(len(commands), 1, messages)
        words = shlex.split(commands[0])
        self.assertEqual(words[:3], ['dbgear', '--project', self.folder])
        self.assertEqual(words[3:], list(expected))
        return words

    def assert_no_command(self, messages, *reasons):
        self.assertEqual(messages[0], HEADER + KEY)
        text = '\n'.join(messages)
        self.assertNotIn('--restore-only', text)
        self.assertNotIn('dbgear ', text)
        for reason in reasons:
            self.assertIn(reason, text)

    def run_command(self, words):
        """Run a shown command through the real CLI and return the statements it executed."""
        self.server.fail_on = self.server.fail_on_commit = None
        self.server.statements.clear()
        with mock.patch.object(engine, 'get_connection', self.server.connect), \
                mock.patch.object(main, 'entry_points', return_value=[]), \
                mock.patch.object(main.logging, 'basicConfig'), \
                mock.patch.object(sys, 'argv', words):
            self.assertEqual(main.execute(), 0)
        return [' '.join(s.split()) for s in self.server.statements if not s.startswith('-- params')]


class TestKeyAndOriginalError(RecoveryTestCase):

    def test_given_key(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', target='a')
        self.assertEqual(messages[0], HEADER + KEY)
        self.assertIn(f'backup: db1.bak_a_{KEY}', messages)
        self.assertIs(type(self.error), ServerError)
        self.assertTrue(str(self.error).startswith('INSERT INTO db1.a'))

    def test_generated_key(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', target='a', backup_key=None)
        backup = next(name for _, _, name in self.server.objects if name.startswith('bak_a_'))
        key = backup.removeprefix('bak_a_')
        self.assertEqual(messages[0], HEADER + key)
        self.assert_command(
            messages, 'apply', 'local', 'dev', '--target', 'a', '--restore-only', '--backup-key', key)

    def test_failure_of_the_guide_keeps_the_original_error(self):
        self.add_database('db1', 'a', a='update_diff')
        with mock.patch.object(operations, '_recovery_state', side_effect=RuntimeError('guide')):
            messages = self.fail('INSERT INTO db1.a', target='a')
        self.assertEqual(messages[0], HEADER + KEY)
        self.assertIn('RuntimeError: guide', messages[-1])

    def test_interrupt(self):
        self.add_database('db1', 'a', a='update_diff')
        with mock.patch.object(operations.table, 'insert', side_effect=KeyboardInterrupt):
            messages = self.fail(target='a', expected=KeyboardInterrupt)
        self.assertEqual(messages[0], HEADER + KEY)


class TestCommandByTarget(RecoveryTestCase):

    def test_command_restores_the_table(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', database='db1', target='a')
        words = self.assert_command(
            messages, 'apply', 'local', 'dev', '--database', 'db1', '--target', 'a', '--restore-only', '--backup-key', KEY)
        self.assertEqual(self.run_command(words), [
            'INSERT INTO db1.a (`id`, `name`) VALUES (:id, :name)',
            f'INSERT IGNORE INTO db1.a (`id`, `name`) SELECT `id`, `name` FROM db1.bak_a_{KEY}',
        ])

    def test_table_without_datamodel(self):
        self.add_database('db1', 'a')
        messages = self.fail('INSERT IGNORE INTO db1.a', target='a', restore_backup=True)
        words = self.assert_command(
            messages, 'apply', 'local', 'dev', '--target', 'a', '--restore-only', '--backup-key', KEY, '--restore-backup')
        self.assertEqual(self.run_command(words), [f'INSERT IGNORE INTO db1.a (`id`, `name`) SELECT `id`, `name` FROM db1.bak_a_{KEY}'])

    def test_patch_is_kept(self):
        self.add_database('db1', 'a')
        patch = f'{self.folder}/my patch.yaml'
        self.write('my patch.yaml', {'name': 'a', 'columns': {'id': 'id'}})
        messages = self.fail('INSERT INTO db1.a', target='a', patch=patch)
        words = self.assert_command(
            messages, 'apply', 'local', 'dev', '--target', 'a', '--restore-only', '--backup-key', KEY, '--patch', patch)
        self.assertEqual(self.run_command(words), [f'INSERT INTO db1.a ( id ) SELECT id FROM db1.bak_a_{KEY}'])

    def test_default_project_is_omitted(self):
        op = mock.Mock(ymd=KEY)
        op.project.folder = 'database'
        command = operations._recovery_command(op, [(None, None, [None])], 'dev', None, 'a', None, 'local', None)
        self.assertEqual(command, f'dbgear apply local dev --target a --restore-only --backup-key {KEY}')


class TestCommandByAll(RecoveryTestCase):

    def test_command_restores_the_tables(self):
        self.add_database('db1', 'a', 'b', 'c', a='update_diff', b='manual')
        messages = self.fail('INSERT INTO db1.a', all='delta')
        words = self.assert_command(
            messages, 'apply', 'local', 'dev', '--all', 'delta', '--restore-only', '--backup-key', KEY)
        self.assertIn('- no datamodel, or sync_mode manual with --all: db1.b, db1.c', messages)
        self.assertEqual(self.run_command(words), [
            'INSERT INTO db1.a (`id`, `name`) VALUES (:id, :name)',
            f'INSERT IGNORE INTO db1.a (`id`, `name`) SELECT `id`, `name` FROM db1.bak_a_{KEY}',
        ])

    def test_arguments_with_spaces(self):
        self.write('dev/environ.yaml', {'description': 'dev', 'deployments': {"it's local": 'url'}})
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', all='delta', deploy="it's local")
        words = self.assert_command(
            messages, 'apply', "it's local", 'dev', '--all', 'delta', '--restore-only', '--backup-key', KEY)
        self.assertEqual(len(self.run_command(words)), 2)

    def test_database_with_spaces(self):
        op = mock.Mock(ymd=KEY)
        op.project.folder = 'my project'
        command = operations._recovery_command(op, [(None, None, [None])], 'dev', 'my db', None, 'delta', 'local', None)
        self.assertEqual(shlex.split(command), [
            'dbgear', '--project', 'my project', 'apply', 'local', 'dev', '--database', 'my db', '--all', 'delta',
            '--restore-only', '--backup-key', KEY])


class TestNoCommand(RecoveryTestCase):

    def test_all_drop(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', all='drop')
        self.assert_no_command(messages, '--all drop deletes the backups')

    def test_drop_database_may_be_partial(self):
        self.add_database('db1', 'a', a='update_diff')
        self.assert_no_command(self.fail('DROP DATABASE', all='drop'), '--all drop deletes the backups')

    def test_steps_of_recreation(self):
        for statement, reason in (
            (f'CREATE TABLE db1.bak_b_{KEY}', 'the backup was not completed, and the table was not dropped: db1.b'),
            ('DROP TABLE db1.b', 'dropping it was not completed: db1.b'),
            ('CREATE TABLE db1.b ', 'were not fully created: db1.b'),
        ):
            with self.subTest(statement):
                self.server = FailingServer()
                self.add_database('db1', 'a', 'b', a='update_diff')
                self.assert_no_command(self.fail(statement, all='delta'), reason)

    def test_index_and_trigger_of_the_table(self):
        content = {'displayName': 'a', 'columns': [], 'indexes': [{'columns': ['id'], 'indexName': 'ix'}]}
        self.write('dev/schema.yaml', {'schemas': {'main': {
            'tables': {'a': content},
            'triggers': {'trg': {
                'displayName': 't', 'tableName': 'a', 'timing': 'BEFORE', 'event': 'INSERT', 'body': 'SET NEW.id = 1'}},
        }}})
        for statement in ('CREATE INDEX', 'CREATE TRIGGER'):
            with self.subTest(statement):
                self.server = FailingServer()
                self.add_database('db1', 'a', a='update_diff')
                self.assert_no_command(self.fail(statement, target='a'), 'were not fully created: db1.a')

    def test_new_table_has_no_backup(self):
        self.add_database('db1', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', target='a')
        self.assert_no_command(messages, 'the table did not exist before this run: db1.a')

    def test_drop_create_is_not_restored(self):
        self.add_database('db1', 'a', a='drop_create')
        messages = self.fail('INSERT INTO db1.a', target='a')
        self.assert_no_command(messages, 'sync_mode drop_create does not restore the backup: db1.a')

    def test_data_already_inserted(self):
        self.add_database('db1', 'a', a='update_diff')
        # 復元で失敗したときは、初期データの投入が確定している。
        messages = self.fail('INSERT IGNORE INTO db1.a', target='a')
        self.assert_no_command(messages, 'would be inserted twice: db1.a')

    def test_some_sources_already_inserted(self):
        columns = [_column('id', 'INT'), {**_column('name', 'TEXT'), 'nullable': False}]
        self.write('schema.yaml', {'schemas': {'main': {'tables': {'a': {'displayName': 'a', 'columns': columns}}}}})
        self.add_database('db1', 'a', a='update_diff')
        self.write('dev/db1/main@a#1.dat', [{'id': 2}])  # 必須の name が無いので投入できない
        messages = self.fail(target='a', expected=ValueError)
        self.assert_no_command(messages, 'would be inserted twice: db1.a')

    def test_commit_result_is_unknown(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail(fail_on_commit=1, target='a')
        self.assert_no_command(messages, 'would be inserted twice: db1.a')

    def test_engine_without_transaction(self):
        self.write('dev/schema.yaml', {'schemas': {'main': {'tables': {'a': {
            'displayName': 'a', 'mysqlOptions': {'engine': 'MyISAM'},
            'columns': [{'columnName': 'id', 'displayName': 'id', 'nullable': True, 'columnType': {'columnType': 'INT', 'baseType': 'INT'}}],
        }}}}})
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', target='a')
        self.assert_no_command(messages, 'would be inserted twice: db1.a')

    def test_table_inserted_before_the_failed_one(self):
        self.add_database('db1', 'a', 'b', a='update_diff', b='update_diff')
        self.write('dev/db1/main@b.yaml', {
            'description': 'b', 'sync_mode': 'update_diff', 'data_type': 'yaml', 'dependencies': ['main@a']})
        messages = self.fail('INSERT INTO db1.b', all='delta')
        self.assert_no_command(messages, 'would be inserted twice: db1.a')
        self.assertIn(f'backup: db1.bak_b_{KEY}', messages)

    def test_later_database_failed(self):
        for name in ('db1', 'db2'):
            self.add_database(name, 'a', a='update_diff')
        for options in ({'all': 'delta'}, {'target': 'a'}):
            with self.subTest(**options):
                self.server = FailingServer()
                for name in ('db1', 'db2'):
                    self.add_tables(name, 'a')
                messages = self.fail('INSERT INTO db2.a', **options)
                self.assert_no_command(messages, 'would be inserted twice: db1.a')
                self.assertIn(f'backup: db2.bak_a_{KEY}', messages)

    def test_later_database_is_not_processed(self):
        for name in ('db1', 'db2'):
            self.add_database(name, 'a', a='update_diff')
        messages = self.fail('INSERT INTO db1.a', all='delta')
        self.assert_no_command(messages, 'was not recreated in this run, so its rows and backup are not confirmed: db2.a')

    def test_backup_of_a_later_database_failed(self):
        for name in ('db1', 'db2'):
            self.add_database(name, 'a', a='update_diff')
        messages = self.fail(f'CREATE TABLE db2.bak_a_{KEY}', target='a')
        self.assert_no_command(
            messages, 'would be inserted twice: db1.a', 'the backup was not completed, and the table was not dropped: db2.a')

    def test_restore_only(self):
        self.add_database('db1', 'a', f'bak_a_{KEY}', a='update_diff')
        messages = self.fail('INSERT IGNORE INTO db1.a', target='a', restore_only=True)
        self.assert_no_command(messages, 'would be inserted twice: db1.a')

    def test_restore_only_to_a_missing_database(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a', ROWS)
        messages = self.fail('INSERT INTO db1.a', target='a', restore_only=True)
        self.assert_no_command(messages, 'its rows and backup are not confirmed: db1.a')

    def test_no_restore(self):
        self.add_database('db1', 'a', a='update_diff')
        messages = self.fail('CREATE TABLE db1.a ', target='a', no_restore=True)
        self.assert_no_command(messages, 'not checked because of --no-restore')

    def test_index_only(self):
        self.write('dev/schema.yaml', {'schemas': {'main': {'tables': {'a': {
            'displayName': 'a', 'columns': [], 'indexes': [{'columns': ['id'], 'indexName': 'ix'}]}}}}})
        self.add_database('db1', 'a')
        self.server.objects.add(('db1', 'index', 'ix'))
        messages = self.fail('CREATE INDEX', target='a', index_only=True)
        self.assert_no_command(messages, 'only indexes were being recreated')

    def test_mappings_share_a_table(self):
        for name in ('m1', 'm2'):
            self.add_mapping(name, deploy=False)
            self.add_model(name, 'a', ROWS)
        self.write('dev/tenant.yaml', {'tenants': {
            name: {'ref': name, 'databases': [{'database': 'db1'}]} for name in ('m1', 'm2')}})
        self.add_tables('db1', 'a')
        messages = self.fail('INSERT INTO db1.a', target='a')
        self.assert_no_command(messages, 'more than one mapping inserts data into the table: db1.a')


class TestNoGuide(RecoveryTestCase):

    def setUp(self):
        super().setUp()
        self.add_database('db1', 'a', a='update_diff')

    def test_preflight_failure(self):
        self.write('dev/db1/main@a.dat', '[')
        messages = self.fail(target='a', expected=operations.ApplyPreflightError)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith('preflight: '))

    def test_connection_failure(self):
        self.server.connect = mock.Mock(side_effect=ServerError)
        self.assertEqual(self.fail(target='a'), [])

    def test_query_failure(self):
        for statement in ('SHOW DATABASES', 'SELECT'):
            for options in ({'target': 'a'}, {'all': 'delta'}):
                with self.subTest(statement, **options):
                    self.assertEqual(self.fail(statement, **options), [])

    def test_first_change_failed(self):
        self.assertEqual(self.fail(f'CREATE TABLE db1.bak_a_{KEY}', target='a'), [])

    def test_restore_only_failed_before_commit(self):
        self.assertEqual(self.fail('INSERT INTO db1.a', target='a', restore_only=True), [])

    def test_dryrun(self):
        with mock.patch.object(operations.table, 'insert', side_effect=ServerError), \
                mock.patch.object(engine, 'print', create=True):
            self.assertEqual(self.fail(target='a', dryrun=True), [])

    def test_success(self):
        with self.assertNoLogs(operations.logger, 'ERROR'):
            self.apply(all='delta', backup_key=KEY)
        self.assertIn(('db1', 'table', f'bak_a_{KEY}'), self.server.objects)


if __name__ == "__main__":
    unittest.main()
