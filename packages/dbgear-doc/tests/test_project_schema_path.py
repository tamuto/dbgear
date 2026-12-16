"""doc / svg / drawio read the schema from the location the project resolves."""
import os
import tempfile
import unittest
from argparse import ArgumentParser
from pathlib import Path
from unittest import mock

import yaml

from dbgear.models.project import Project
from dbgear_doc import command, er_diagram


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


def parse(argv: list[str]):
    parser = ArgumentParser()
    sub = parser.add_subparsers(dest='command')
    command.register_commands(sub)
    return parser.parse_args(argv)


class TestPluginSchemaPath(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project_dir = self.root / 'tests' / 'database'
        self.shared_dir = self.root / 'allesc' / 'database'
        write(self.shared_dir / 'schema.yaml', schema_yaml('shared_table'))
        write(self.project_dir / 'schema.yaml', schema_yaml('local_table'))
        # diagram.yaml next to the external schema must not be used.
        write(self.shared_dir / 'diagram.yaml', 'categories: {}\n')
        write(self.project_dir / 'diagram.yaml', 'categories: {}\n')
        self.template = self.root / 'tpl' / 'list.md.j2'
        write(self.template, '{% for n, s in schemas.items() %}{% for t in s.tables %}'
                             '{{ t.table_name }}\n{% endfor %}{% endfor %}')
        self.out = self.root / 'out'
        self.out.mkdir()
        self._cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def write_project(self, schema: str | None = None) -> None:
        data = {'project_name': 'p', 'description': 'd'}
        if schema is not None:
            data['schema'] = schema
        write(self.project_dir / 'project.yaml', yaml.safe_dump(data))

    def run_all(self, folder: str) -> dict[str, str]:
        """Run doc / svg / drawio and return each output text."""
        project = Project.load(folder)
        outputs = {}
        doc_out = self.out / 'doc.md'
        self.assertTrue(command.execute(parse([
            'doc', '-o', str(doc_out), '--template', str(self.template), '--scope', 'schema']), project))
        outputs['doc'] = doc_out.read_text(encoding='utf-8')
        for cmd in ['svg', 'drawio']:
            out = self.out / f'er.{cmd}'
            self.assertTrue(command.execute(parse([cmd, '-o', str(out)]), project))
            outputs[cmd] = out.read_text(encoding='utf-8')
        return outputs

    def assert_tables(self, outputs: dict[str, str], expected: str, unexpected: str) -> None:
        for cmd, text in outputs.items():
            with self.subTest(cmd=cmd):
                self.assertIn(expected, text)
                self.assertNotIn(unexpected, text)

    def test_default(self):
        self.write_project()
        self.assert_tables(self.run_all(str(self.project_dir)), 'local_table', 'shared_table')

    def test_relative_from_different_cwd(self):
        self.write_project('../../allesc/database/schema.yaml')
        for cwd, folder in [(self.root, 'tests/database'), (self.project_dir, '.')]:
            with self.subTest(cwd=str(cwd)):
                os.chdir(cwd)
                self.assert_tables(self.run_all(folder), 'shared_table', 'local_table')

    def test_absolute(self):
        self.write_project(str(self.shared_dir / 'schema.yaml'))
        self.assert_tables(self.run_all(str(self.project_dir)), 'shared_table', 'local_table')

    def test_diagram_config_is_read_from_project_folder(self):
        self.write_project('../../allesc/database/schema.yaml')
        project = Project.load(str(self.project_dir))
        with mock.patch.object(er_diagram, 'load_diagram_config',
                               wraps=er_diagram.load_diagram_config) as spy:
            for cmd in ['svg', 'drawio']:
                self.assertTrue(command.execute(
                    parse([cmd, '-o', str(self.out / f'er.{cmd}')]), project))
        self.assertEqual([str(c.args[0]) for c in spy.call_args_list],
                         [str(self.project_dir)] * 2)

    def test_missing_explicit_file_returns_false_with_path(self):
        self.write_project('../missing/schema.yaml')
        project = Project.load(str(self.project_dir))
        for argv in [
            ['doc', '-o', str(self.out / 'doc.md'), '--template', str(self.template)],
            ['svg', '-o', str(self.out / 'er.svg')],
            ['drawio', '-o', str(self.out / 'er.drawio')],
        ]:
            with self.subTest(cmd=argv[0]):
                with self.assertLogs(level='ERROR') as logs:
                    self.assertIs(command.execute(parse(argv), project), False)
                self.assertIn(project.schema_path, '\n'.join(logs.output))
                self.assertFalse((self.out / argv[2].rsplit('/', 1)[-1]).exists())


if __name__ == '__main__':
    unittest.main()
