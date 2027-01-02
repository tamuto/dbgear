"""`apply` must check everything it is going to insert before it changes any database.

The project is read from real files. Only the database server is replaced, by
the in-memory one of test_operations_dryrun.
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from unittest import mock

import yaml

from dbgear import operations
from dbgear.dbio import engine
from dbgear.models.datasources import yamlsource
from dbgear.models.project import Project

from test_operations_dryrun import FakeServer

KEY = '20270101000000'
TESTS_ROOT = os.path.dirname(os.path.abspath(__file__))


def _column(name, base_type):
    return {
        'columnName': name, 'displayName': name, 'nullable': True,
        'columnType': {'columnType': base_type, 'baseType': base_type},
    }


class ProjectTestCase(unittest.TestCase):
    """Builds a project folder with tables a, b and c, each having the columns id and name."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name
        self.server = FakeServer()
        self.write('project.yaml', {'project_name': 'test', 'description': 'test'})
        self.write('dev/environ.yaml', {'description': 'dev', 'deployments': {'local': 'url'}, 'settings': {'greeting': 'hello'}})
        self.write('schema.yaml', {'schemas': {'main': {'tables': {
            name: {'displayName': name, 'columns': [_column('id', 'INT'), _column('name', 'TEXT')]}
            for name in ('a', 'b', 'c')
        }}}})

    def write(self, path, content):
        path = os.path.join(self.folder, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content if isinstance(content, str) else yaml.safe_dump(content))

    def add_mapping(self, name, deploy=True):
        self.write(f'dev/{name}/_mapping.yaml', {'description': name, 'schemas': ['main'], 'deploy': deploy})

    def add_model(self, mapping, table, data=None, sync_mode='update_diff', **options):
        """Add a datamodel. Without data, its data source file is missing."""
        self.write(f'dev/{mapping}/main@{table}.yaml', {
            'description': table, 'sync_mode': sync_mode, 'data_type': 'yaml', **options})
        if data is not None:
            self.write(f'dev/{mapping}/main@{table}.dat', data)

    def add_tables(self, database, *tables):
        self.server.databases.add(database)
        self.server.objects |= {(database, 'table', name) for name in tables}

    def apply(self, database=None, target=None, all=None, deploy='local', **options):
        with mock.patch.object(engine, 'get_connection', self.server.connect):
            operations.apply(Project.load(self.folder), 'dev', database, target, all, deploy, **options)

    def inserted(self):
        """(table, rows) of each INSERT of initial data, in order."""
        result = []
        for sql, params in zip(self.server.statements, self.server.statements[1:]):
            if sql.split()[0] == 'INSERT' and params.startswith('-- params: '):
                result.append((sql.split()[2], yaml.safe_load(params.removeprefix('-- params: '))))
        return result

    def assert_stopped_before_change(self, **options):
        """Apply must fail in the preflight. Returns the logged problems."""
        with self.assertLogs(operations.logger, 'ERROR') as logs, \
                self.assertRaises(operations.ApplyPreflightError):
            self.apply(**options)
        self.assertEqual(self.server.statements, [])
        self.assertEqual(self.server.commits, 0)
        return [record.getMessage() for record in logs.records]


class TestStopsBeforeChange(ProjectTestCase):

    def test_problem_only_in_a_later_database(self):
        for name in ('db1', 'db2'):
            self.add_mapping(name)
            self.add_tables(name, 'a')
        self.add_model('db1', 'a', [{'id': 1, 'name': 'x'}])
        self.add_model('db2', 'a')

        for options in ({'all': 'delta'}, {'all': 'drop'}, {'target': 'a'}, {'target': 'a', 'dryrun': True}):
            with self.subTest(**options):
                problems = self.assert_stopped_before_change(**options)
                self.assertEqual(len(problems), 1)
                self.assertIn('db2.a (main@a.dat)', problems[0])

    def test_reports_every_problem(self):
        self.add_mapping('db1')
        self.add_mapping('db2')
        # テーブルの未定義と、同じ datamodel の複数のデータソースの問題
        self.add_model('db1', 'missing')
        self.write('dev/db1/main@missing#1.dat', '- id: [1\n')
        self.write('dev/db1/main@missing#2.dat', '- plain text\n')
        self.write('dev/db1/main@missing#3.dat', [{'id': 1, 'name': 'valid'}])
        self.write('dev/db1/main@b.yaml', 'description: [broken\n')
        self.add_model('db1', 'c', [], data_type='unknown')
        self.add_model('db2', 'a', '')

        problems = self.assert_stopped_before_change(all='delta')

        expected = [
            ('db1.b (main@b.yaml)', 'failed to load the datamodel', 'ParserError'),
            ('db1.c', 'failed to list data sources', "DataSource for 'unknown' not found"),
            ('db1.missing', 'table is not defined in the schema', ''),
            ('db1.missing (main@missing.dat)', 'failed to load', 'does not exist'),
            ('db1.missing (main@missing#1.dat)', 'failed to load', 'ParserError'),
            ('db1.missing (main@missing#2.dat)', 'failed to expand variables', 'AttributeError'),
            ('db2.a (main@a.dat)', 'failed to expand variables', 'TypeError'),
        ]
        self.assertEqual(len(problems), len(expected), problems)
        for place, reason, cause in expected:
            with self.subTest(place=place, reason=reason):
                found = [p for p in problems if p.startswith(f'preflight: {place}: {reason}') and cause in p]
                self.assertEqual(len(found), 1, problems)

    def test_circular_dependency_is_reported_with_other_problems(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a', [], dependencies=['main@b'])
        self.add_model('db1', 'b', dependencies=['main@a'])

        problems = self.assert_stopped_before_change(all='delta')

        self.assertEqual(len(problems), 2)
        self.assertIn('failed to resolve data insertion order', problems[0])
        self.assertIn('db1.b (main@b.dat)', problems[1])

    def test_checks_manual_by_target(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a', sync_mode='manual')
        self.assertEqual(len(self.assert_stopped_before_change(target='a')), 1)

    def test_checks_restore_only(self):
        self.add_mapping('db1')
        self.add_tables('db1', 'a', f'bak_a_{KEY}')
        self.add_model('db1', 'a')
        for options in ({'target': 'a'}, {'all': 'delta'}):
            with self.subTest(**options):
                problems = self.assert_stopped_before_change(restore_only=True, backup_key=KEY, **options)
                self.assertEqual(len(problems), 1)


class TestIgnoresWhatIsNotInserted(ProjectTestCase):

    def setUp(self):
        super().setUp()
        self.add_mapping('db1')
        self.add_model('db1', 'a', [{'id': 1, 'name': 'x'}])

    def test_other_databases(self):
        self.add_mapping('db2')
        self.add_model('db2', 'a')
        self.apply(database='db1', all='delta')
        self.assertEqual([name for name, _ in self.inserted()], ['db1.a'])

    def test_other_tables(self):
        self.add_model('db1', 'b')
        self.add_model('db1', 'missing')
        self.write('dev/db1/main@c.yaml', 'description: [broken\n')
        self.apply(target='a')
        self.assertEqual([name for name, _ in self.inserted()], ['db1.a'])

    def test_manual_by_all(self):
        self.add_model('db1', 'b', sync_mode='manual')
        self.add_model('db1', 'missing', sync_mode='manual')
        self.apply(all='delta')
        self.assertEqual([name for name, _ in self.inserted()], ['db1.a'])

    def test_no_restore(self):
        self.add_model('db1', 'b')
        self.add_model('db1', 'missing')
        for options in ({'target': 'b'}, {'all': 'drop'}):
            with self.subTest(**options):
                self.apply(no_restore=True, **options)
                self.assertEqual(self.inserted(), [])
                self.assertIn(('db1', 'table', 'b'), self.server.objects)

    def test_index_only(self):
        self.add_model('db1', 'b')
        self.add_tables('db1', 'b')
        self.apply(target='b', index_only=True)
        self.assertEqual(self.server.commits, 1)


class TestInsertsPreparedData(ProjectTestCase):

    def test_reads_and_expands_each_source_once_in_dependency_order(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a', [{'id': 1, 'name': '$greeting'}], dependencies=['main@c'])
        self.add_model('db1', 'b', [{'id': 2, 'name': '$undefined'}])
        self.add_model('db1', 'c', [{'id': 3, 'name': 'c'}])
        self.write('dev/db1/main@c#1.dat', [{'id': 4, 'name': 'c1'}])
        self.write('dev/db1/main@c#2.dat', [{'id': 5, 'name': 'c2'}])

        loaded = []
        load = yamlsource.DataSource.load

        def counted_load(source):
            # 読み込みはすべて、最初の変更より前に終わる。
            self.assertEqual(self.server.statements, [])
            loaded.append(source.filename)
            load(source)

        with mock.patch.object(yamlsource.DataSource, 'load', counted_load), \
                mock.patch.object(operations, 'expand_variables', wraps=operations.expand_variables) as expand:
            self.apply(all='delta')

        self.assertEqual(sorted(loaded), ['main@a.dat', 'main@b.dat', 'main@c#1.dat', 'main@c#2.dat', 'main@c.dat'])
        self.assertEqual(expand.call_count, 5)
        inserted = self.inserted()
        self.assertCountEqual(inserted, [
            ('db1.a', [{'id': 1, 'name': 'hello'}]),
            ('db1.b', [{'id': 2, 'name': '$undefined'}]),
            ('db1.c', [{'id': 3, 'name': 'c'}]),
            ('db1.c', [{'id': 4, 'name': 'c1'}]),
            ('db1.c', [{'id': 5, 'name': 'c2'}]),
        ])
        self.assertEqual([rows[0]['id'] for name, rows in inserted if name != 'db1.b'], [3, 4, 5, 1])

    def test_values_are_kept_per_tenant(self):
        self.add_mapping('shared', deploy=False)
        self.add_model('shared', 'a', [{'id': 1, 'name': '$tenant_name'}])
        self.write('dev/tenant.yaml', {'tenants': {'t': {
            'ref': 'shared', 'databases': [{'database': 'tenant1'}, {'database': 'tenant2'}]}}})

        self.apply(all='delta')

        self.assertEqual(self.inserted(), [
            ('tenant1.a', [{'id': 1, 'name': 'tenant1'}]),
            ('tenant2.a', [{'id': 1, 'name': 'tenant2'}]),
        ])

    def test_rows_shared_by_python_sources_are_not_mixed(self):
        rows = []

        class DataSource:
            settings = {}
            filename = 'shared'
            data = rows

            def __init__(self, tenant_name, **_):
                self.tenant_name = tenant_name

            def load(self):
                rows[:] = [{'id': 1, 'name': self.tenant_name}]

        self.add_mapping('shared', deploy=False)
        self.add_model('shared', 'a', data_type='python', data_path='stub_shared_source')
        self.write('dev/tenant.yaml', {'tenants': {'t': {
            'ref': 'shared', 'databases': [{'database': 'tenant1'}, {'database': 'tenant2'}]}}})

        with mock.patch.dict(sys.modules, stub_shared_source=types.SimpleNamespace(DataSource=DataSource)):
            self.apply(all='delta')

        self.assertEqual([rows[0]['name'] for _, rows in self.inserted()], ['tenant1', 'tenant2'])


class TestExitCode(ProjectTestCase):

    RUNNER = textwrap.dedent('''
        import sys
        from unittest import mock

        import dbgear.main as main
        from dbgear.dbio import engine
        from test_operations_dryrun import FakeServer

        server = FakeServer(['db1'], [('db1', 'table', 'a')])
        sys.argv = ['dbgear'] + sys.argv[1:]
        try:
            with mock.patch.object(engine, 'get_connection', server.connect):
                sys.exit(main.execute())
        finally:
            print('CHANGES', len(server.statements), server.commits)
    ''')

    def run_cli(self, *args):
        paths = [os.path.dirname(TESTS_ROOT), TESTS_ROOT, os.environ.get('PYTHONPATH', '')]
        return subprocess.run(
            [sys.executable, '-c', self.RUNNER, '--project', self.folder, 'apply', 'local', 'dev', *args],
            env={**os.environ, 'PYTHONPATH': os.pathsep.join(paths)}, capture_output=True, text=True)

    def test_preflight_failure(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a')
        for args in (['--all', 'delta'], ['--target', 'a']):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('preflight: db1.a (main@a.dat)', result.stderr)
                self.assertIn('CHANGES 0 0', result.stdout)
                self.assertNotIn('--restore-only', result.stderr)
                self.assertNotIn('--backup-key', result.stderr)

    def test_success(self):
        self.add_mapping('db1')
        self.add_model('db1', 'a', [{'id': 1, 'name': 'x'}])
        result = self.run_cli('--all', 'delta')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('CHANGES 0 0', result.stdout)


if __name__ == "__main__":
    unittest.main()
