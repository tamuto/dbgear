"""Tests for the ``schema`` item of project.yaml (location of the schema file)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from dbgear import operations
from dbgear.models.project import Project


def schema_yaml(table_name: str) -> str:
    return f"""\
schemas:
  main:
    tables:
      {table_name}:
        displayName: {table_name}
        columns:
        - columnName: id
          displayName: ID
          columnType:
            columnType: INT
            baseType: INT
          nullable: false
          primaryKey: 1
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def write_project(folder: Path, schema: str | None = None) -> None:
    data = {'project_name': 'p', 'description': 'd'}
    if schema is not None:
        data['schema'] = schema
    write(folder / 'project.yaml', yaml.safe_dump(data))


def write_env(folder: Path, env: str = 'dev', env_schema: str | None = None) -> None:
    write(folder / env / 'environ.yaml', yaml.safe_dump({
        'description': 'env',
        'deployments': {'local': 'mysql+pymysql://u:p@localhost'},
    }))
    write(folder / env / 'main' / '_mapping.yaml', yaml.safe_dump({
        'description': 'main',
        'schemas': ['main'],
        'deploy': True,
    }))
    if env_schema is not None:
        write(folder / env / 'schema.yaml', env_schema)


def table_names(project: Project) -> list[str]:
    return sorted(project.schemas['main'].tables.tables.keys())


class TestSchemaPath(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project_dir = self.root / 'tests' / 'database'
        self.shared = self.root / 'allesc' / 'database' / 'schema.yaml'
        write(self.shared, schema_yaml('shared_table'))
        # A local schema.yaml that must NOT be read when ``schema`` is given.
        write(self.project_dir / 'schema.yaml', schema_yaml('local_table'))
        self._cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def test_default_reads_project_schema(self):
        write_project(self.project_dir)
        project = Project.load(str(self.project_dir))
        self.assertEqual(project.schema_path, os.path.join(str(self.project_dir), 'schema.yaml'))
        self.assertEqual(table_names(project), ['local_table'])

    def test_relative_path_is_resolved_from_project_folder(self):
        write_project(self.project_dir, '../../allesc/database/schema.yaml')
        # Same project from different working directories.
        for cwd, folder in [
            (self.root, 'tests/database'),
            (self.project_dir, '.'),
            (self.root / 'allesc', str(self.project_dir)),
        ]:
            with self.subTest(cwd=str(cwd)):
                os.chdir(cwd)
                project = Project.load(folder)
                self.assertEqual(
                    os.path.realpath(project.schema_path), os.path.realpath(self.shared))
                self.assertEqual(table_names(project), ['shared_table'])

    def test_absolute_path(self):
        write_project(self.project_dir, str(self.shared))
        project = Project.load(str(self.project_dir))
        self.assertEqual(project.schema_path, str(self.shared))
        self.assertEqual(table_names(project), ['shared_table'])

    def test_missing_explicit_file_raises_with_path(self):
        write_project(self.project_dir, '../missing/schema.yaml')
        project = Project.load(str(self.project_dir))
        with self.assertRaises(FileNotFoundError) as cm:
            project.schemas
        self.assertIn(project.schema_path, str(cm.exception))
        self.assertIn('missing', str(cm.exception))


class TestSaveKeepsSchema(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def saved(self) -> dict:
        project = Project.load(str(self.folder))
        project.save()
        return yaml.safe_load((self.folder / 'project.yaml').read_text(encoding='utf-8'))

    def test_values_are_kept_as_written(self):
        for value in ['../../allesc/database/schema.yaml', '/srv/shared/schema.yaml', 'schema.yaml']:
            with self.subTest(value=value):
                write_project(self.folder, value)
                self.assertEqual(self.saved()['schema'], value)

    def test_omitted_stays_omitted(self):
        write_project(self.folder)
        self.assertNotIn('schema', self.saved())


class TestApplyUsesSchemaPath(unittest.TestCase):
    """apply builds the schema from the resolved file (DB access is replaced)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project_dir = self.root / 'tests' / 'database'
        self.shared = self.root / 'allesc' / 'database' / 'schema.yaml'
        write(self.shared, schema_yaml('shared_table'))
        write(self.project_dir / 'schema.yaml', schema_yaml('local_table'))
        self._cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def run_apply(self, folder: str) -> list[str]:
        """Run apply and return the table names passed to create_table."""
        applied = []

        def fake_create_table(op, map, schema, all, target, restore_only=False):
            applied.extend(sorted(schema.tables.tables.keys()))

        with mock.patch.object(operations.engine, 'get_connection', return_value=mock.MagicMock()), \
                mock.patch.object(operations.Operation, 'create_database'), \
                mock.patch.object(operations.Operation, 'create_table', fake_create_table), \
                mock.patch.object(operations.Operation, 'insert_data'):
            operations.apply(Project.load(folder), 'dev', None, None, 'drop', 'local')
        return applied

    def test_default(self):
        write_project(self.project_dir)
        write_env(self.project_dir)
        self.assertEqual(self.run_apply(str(self.project_dir)), ['local_table'])

    def test_relative_from_other_cwd(self):
        write_project(self.project_dir, '../../allesc/database/schema.yaml')
        write_env(self.project_dir)
        os.chdir(self.root)
        self.assertEqual(self.run_apply('tests/database'), ['shared_table'])
        os.chdir(self.project_dir)
        self.assertEqual(self.run_apply('.'), ['shared_table'])

    def test_absolute(self):
        write_project(self.project_dir, str(self.shared))
        write_env(self.project_dir)
        self.assertEqual(self.run_apply(str(self.project_dir)), ['shared_table'])

    def test_environ_schema_is_still_merged(self):
        write_project(self.project_dir, '../../allesc/database/schema.yaml')
        write_env(self.project_dir, env_schema=schema_yaml('env_table'))
        self.assertEqual(self.run_apply(str(self.project_dir)), ['env_table', 'shared_table'])

    def test_missing_explicit_file_fails_with_path(self):
        write_project(self.project_dir, '../missing/schema.yaml')
        write_env(self.project_dir)
        with self.assertRaises(FileNotFoundError) as cm:
            self.run_apply(str(self.project_dir))
        self.assertIn(os.path.join('tests', 'missing', 'schema.yaml'), str(cm.exception))


if __name__ == '__main__':
    unittest.main()
