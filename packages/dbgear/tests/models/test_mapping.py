import unittest
import tempfile
import os
import yaml

from dbgear.models.mapping import MappingManager, Mapping
from dbgear.models.schema import Schema, SchemaManager
from dbgear.models.table import Table
from dbgear.models.view import View
from dbgear.models.trigger import Trigger
from dbgear.models.procedure import Procedure
from dbgear.models.exceptions import DBGearEntityExistsError, DBGearEntityRemovalError


class TestMapping(unittest.TestCase):
    """Test MappingManager file I/O operations"""

    def setUp(self):
        """Create temporary directory for test files"""
        self.temp_dir = tempfile.mkdtemp()
        self.env_name = 'common'
        self.mapping_name = 'base'

    def tearDown(self):
        """Clean up temporary files"""
        import shutil
        shutil.rmtree(self.temp_dir)

    def test_mapping_add_and_load(self):
        """Test Mapping add and load operations"""
        # Create test mapping
        mapping = Mapping(
            folder=self.temp_dir,
            environ=self.env_name,
            name=self.mapping_name,
            description='Base mapping for testing',
            schemas=['main'],
            deploy=False
        )
        mapping.save()

        # Verify file exists
        mapping_file = os.path.join(self.temp_dir, self.env_name, self.mapping_name, '_mapping.yaml')
        self.assertTrue(os.path.exists(mapping_file))

        # Verify file content
        with open(mapping_file, 'r', encoding='utf-8') as f:
            saved_data = yaml.safe_load(f)

        self.assertEqual(saved_data['description'], 'Base mapping for testing')
        self.assertEqual(saved_data['schemas'], ['main'])
        # deploy=False is excluded by exclude_defaults
        self.assertEqual(saved_data.get('deploy', False), False)

        # Test load
        mapping_manager = MappingManager(self.temp_dir, self.env_name)
        loaded_mapping = mapping_manager[self.mapping_name]
        self.assertEqual(loaded_mapping.description, 'Base mapping for testing')
        self.assertEqual(loaded_mapping.schemas, ['main'])
        self.assertFalse(loaded_mapping.deploy)

    def test_mapping_load_from_existing_file(self):
        """Test loading Mapping from existing YAML file"""
        # Create directory structure
        mapping_dir = os.path.join(self.temp_dir, self.env_name, 'test1')
        os.makedirs(mapping_dir)

        # Create test mapping data
        mapping_data = {
            'description': 'テスト1データベース',
            'schemas': ['main'],
            'deploy': True,
        }

        # Write test data
        mapping_file = os.path.join(mapping_dir, '_mapping.yaml')
        with open(mapping_file, 'w', encoding='utf-8') as f:
            yaml.dump(mapping_data, f, allow_unicode=True)

        # Test load
        mapping_manager = MappingManager(self.temp_dir, self.env_name)
        loaded_mapping = mapping_manager['test1']

        self.assertEqual(loaded_mapping.description, 'テスト1データベース')
        self.assertEqual(loaded_mapping.schemas, ['main'])
        self.assertTrue(loaded_mapping.deploy)

    def test_mapping_manager_iteration(self):
        """Test MappingManager iteration"""
        # Create multiple mappings
        mappings_data = [
            ('base', 'Base mapping', False),
            ('test1', 'Test 1 mapping', True),
            ('test2', 'Test 2 mapping', False)
        ]
        for name, desc, deploy in mappings_data:
            mapping = Mapping(
                folder=self.temp_dir,
                environ=self.env_name,
                name=name,
                description=desc,
                instances=['main'],
                deploy=deploy
            )
            mapping.save()

        # Test iteration
        mapping_manager = MappingManager(self.temp_dir, self.env_name)
        loaded_mappings = list(mapping_manager)
        self.assertEqual(len(loaded_mappings), 3)

        # Verify mappings are loaded correctly
        mapping_names = [m.name for m in loaded_mappings]
        self.assertIn('base', mapping_names)
        self.assertIn('test1', mapping_names)
        self.assertIn('test2', mapping_names)

    def test_mapping_manager_exceptions(self):
        """Test MappingManager exception handling"""
        # Test add duplicate
        mapping1 = Mapping(
            folder=self.temp_dir,
            environ=self.env_name,
            name='duplicate',
            description='First mapping'
        )
        mapping1.save()
        mapping1.save()

    def test_mapping_remove_operations(self):
        """Test mapping remove operations"""
        mapping = Mapping(
            folder=self.temp_dir,
            environ=self.env_name,
            name='removable',
            description='Mapping to be removed'
        )
        mapping.save()

        # Verify it exists
        mapping_path = os.path.join(self.temp_dir, self.env_name, 'removable')
        self.assertTrue(os.path.exists(mapping_path))

        # Test successful remove
        mapping.delete()
        self.assertFalse(os.path.exists(mapping_path))

        # Test remove with extra files (should fail)
        mapping.save()

        # Add extra file
        extra_file = os.path.join(mapping_path, 'extra_file.txt')
        with open(extra_file, 'w') as f:
            f.write('extra content')

        with self.assertRaises(DBGearEntityRemovalError):
            mapping.delete()

    def test_mapping_roundtrip(self):
        """Test mapping add/load roundtrip"""
        # Create complex mapping
        original_mapping = Mapping(
            folder=self.temp_dir,
            environ=self.env_name,
            name='complex',
            description='複雑なマッピング設定',
            instances=['main', 'sub'],
            deploy=True,
        )
        original_mapping.save()

        # load
        mapping_manager = MappingManager(self.temp_dir, self.env_name)
        loaded_mapping = mapping_manager['complex']

        # Verify all fields
        self.assertEqual(loaded_mapping.description, original_mapping.description)
        self.assertEqual(loaded_mapping.schemas, original_mapping.schemas)
        self.assertEqual(loaded_mapping.deploy, original_mapping.deploy)


def _definition(kind: str, key: str, label: str):
    if kind == 'tables':
        return Table(table_name=key, display_name=label)
    if kind == 'views':
        return View(view_name=key, display_name=label, select_statement='SELECT 1')
    if kind == 'triggers':
        return Trigger(
            trigger_name=key, display_name=label, table_name='t', timing='BEFORE', event='INSERT', body='SET @a = 1')
    return Procedure(procedure_name=key, display_name=label, body='BEGIN END')


def _schemas(kind: str, definitions: dict[str, list[str]], label: str) -> SchemaManager:
    """{スキーマ名: [定義名]} から SchemaManager を作る。label は定義の出所の層を表す。"""
    return SchemaManager(schemas={
        name: Schema(name=name, **{kind: {key: _definition(kind, key, label) for key in keys}})
        for name, keys in definitions.items()
    })


class TestMappingBuildSchema(unittest.TestCase):
    """Test Mapping.build_schema name collision detection"""

    KINDS = ('tables', 'views', 'triggers', 'procedures')

    def _mapping(self, schemas: list[str], name: str = 'base') -> Mapping:
        return Mapping(folder='.', environ='common', name=name, description='test', schemas=schemas)

    def assert_collision(self, mapping: Mapping, project: SchemaManager, environ: SchemaManager | None):
        with self.assertRaises(DBGearEntityExistsError) as context:
            mapping.build_schema(project, environ)
        message = str(context.exception)
        self.assertIn("'dup'", message)
        self.assertIn("schema 'first'", message)
        self.assertIn("schema 'second'", message)

    def test_collision_between_project_schemas(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                project = _schemas(kind, {'first': ['dup'], 'second': ['dup']}, 'project')
                self.assert_collision(self._mapping(['first', 'second']), project, None)

    def test_collision_with_environ_only_definition(self):
        for kind in self.KINDS:
            for order in (['first', 'second'], ['second', 'first']):
                with self.subTest(kind=kind, order=order):
                    project = _schemas(kind, {'first': ['dup']}, 'project')
                    environ = _schemas(kind, {'second': ['dup']}, 'environ')
                    self.assert_collision(self._mapping(order), project, environ)

    def test_environ_overrides_same_schema(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                project = _schemas(kind, {'first': ['dup', 'project_only'], 'second': ['other']}, 'project')
                environ = _schemas(kind, {'first': ['dup', 'environ_only']}, 'environ')

                schema = self._mapping(['first', 'second']).build_schema(project, environ)

                labels = {key: item.display_name for key, item in getattr(schema, f'{kind}_').items()}
                self.assertEqual(labels, {
                    'dup': 'environ',
                    'project_only': 'project',
                    'environ_only': 'environ',
                    'other': 'project',
                })

    def test_same_name_in_separate_mappings_without_environ(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                project = _schemas(kind, {'first': ['dup', 'a'], 'second': ['b'], 'third': ['dup']}, 'project')

                one = self._mapping(['first', 'second'], 'one').build_schema(project, None)
                two = self._mapping(['third', 'second'], 'two').build_schema(project, None)

                self.assertEqual(set(getattr(one, f'{kind}_')), {'dup', 'a', 'b'})
                self.assertEqual(set(getattr(two, f'{kind}_')), {'dup', 'b'})


if __name__ == "__main__":
    unittest.main()
