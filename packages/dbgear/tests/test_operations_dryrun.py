"""`apply --dryrun` must print the same statements that a normal run executes.

The connection is replaced by an in-memory server whose answers to the
existence checks change as statements are executed.
"""
import types
import unittest
from unittest import mock

from dbgear import operations
from dbgear.dbio import engine
from dbgear.models.column import Column
from dbgear.models.column_type import ColumnType
from dbgear.models.index import Index
from dbgear.models.procedure import Procedure
from dbgear.models.schema import Schema
from dbgear.models.table import Table
from dbgear.models.trigger import Trigger
from dbgear.models.view import View

KEY = '20270101000000'
OTHER_KEY = '20260101000000'


def _words(value: str) -> str:
    return ' '.join(value.split())


class FakeResult:

    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def fetchone(self):
        return self.row


class FakeServer:
    """In-memory MySQL server that rejects statements a real server would reject."""

    def __init__(self, databases=(), objects=(), triggers=None):
        self.databases = set(databases)
        self.objects = set(objects)  # (database, kind, name)
        self.triggers = dict(triggers or {})  # (database, name) -> table name
        self.statements = []
        self.commits = 0

    def connect(self, _):
        return self

    def close(self):
        pass

    def commit(self):
        self.commits += 1

    def execute(self, clause, params=None):
        sql = clause.text
        words = sql.split()
        if words[0] in ('SELECT', 'SHOW'):
            return FakeResult(self._query(_words(sql), params))
        self.statements.append(sql)
        if params:
            self.statements.append(f'-- params: {params}')
        self._change(words)
        return None

    def _query(self, sql, params):
        if sql.startswith('SHOW DATABASES'):
            found = params['database_name'] in self.databases
        elif 'information_schema.triggers' in sql:
            table_name = self.triggers.get((params['env'], params['trigger_name']))
            return None if table_name is None else {'EVENT_OBJECT_TABLE': table_name}
        elif 'information_schema.views' in sql:
            found = (params['env'], 'view', params['view_name']) in self.objects
        elif 'information_schema.routines' in sql:
            kind = params['routine_type'].lower()
            found = (params['env'], kind, params['procedure_name']) in self.objects
        elif 'information_schema.statistics' in sql:
            found = (params['env'], 'index', params['index_name']) in self.objects
        else:
            name = params.get('table_name') or params.get('backup_table_name')
            found = (params['env'], 'table', name) in self.objects
        return {'found': True} if found else None

    def _change(self, words):
        verb = words[0]
        if verb in ('INSERT', 'REPLACE'):
            target = words[words.index('INTO') + 1]
            self._require('table', target)
            if 'FROM' in words:
                self._require('table', words[words.index('FROM') + 1])
            return
        kind = words[1].lower()
        if kind == 'database':
            name = words[2]
            if verb == 'CREATE':
                assert name not in self.databases, f'database exists: {name}'
                self.databases.add(name)
            else:
                self.databases.remove(name)
                self.objects = {key for key in self.objects if key[0] != name}
                self.triggers = {key: value for key, value in self.triggers.items() if key[0] != name}
        elif kind == 'index':
            database_name, table_name = words[words.index('ON') + 1].split('.')
            self._toggle((database_name, 'index', words[2]), verb == 'CREATE')
        elif kind == 'trigger':
            database_name, name = words[-1 if verb == 'DROP' else 2].split('.')
            if verb == 'CREATE':
                assert (database_name, name) not in self.triggers, f'trigger exists: {name}'
                self.triggers[(database_name, name)] = words[words.index('ON') + 1].split('.')[1]
            else:
                self.triggers.pop((database_name, name), None)
        else:
            full_name = words[4 if verb == 'DROP' and words[2] == 'IF' else 2].split('(')[0]
            database_name, name = full_name.split('.')
            assert database_name in self.databases, f'no database: {database_name}'
            if verb == 'DROP' and words[2] == 'IF':
                self.objects.discard((database_name, kind, name))
                return
            self._toggle((database_name, kind, name), verb == 'CREATE')
            if kind == 'table' and verb == 'DROP':
                self.objects = {key for key in self.objects if not (key[:2] == (database_name, 'index') and key[2].startswith(name))}
                self.triggers = {
                    key: value for key, value in self.triggers.items()
                    if not (key[0] == database_name and value == name)}

    def _toggle(self, key, create):
        if create:
            assert key not in self.objects, f'already exists: {key}'
            self.objects.add(key)
        else:
            self.objects.remove(key)

    def _require(self, kind, full_name):
        database_name, name = full_name.split('.')
        assert (database_name, kind, name) in self.objects, f'no {kind}: {full_name}'


def _table(name):
    return Table(
        table_name=name,
        display_name=name,
        columns=[Column(
            column_name='id', display_name='id', nullable=False, primary_key=1,
            column_type=ColumnType(column_type='INT', base_type='INT'))],
        indexes=[Index(index_name=f'{name}_IX0', columns=['id'])])


def _trigger(name, table_name):
    return Trigger(
        trigger_name=name, display_name=name, table_name=table_name,
        timing='BEFORE', event='INSERT', body='SET NEW.id = NEW.id')


def _schema(trigger_table='users'):
    return Schema(
        name='main',
        tables={'users': _table('users'), 'logs': _table('logs')},
        views={'v_users': View(view_name='v_users', display_name='v', select_statement='SELECT 1')},
        triggers={'trg': _trigger('trg', trigger_table)},
        procedures={
            'proc': Procedure(procedure_name='proc', display_name='p', body='SELECT 1;'),
            'func': Procedure(procedure_name='func', display_name='f', body='RETURN 1;', return_type='INT'),
        })


class FakeDataModel:

    def __init__(self, table_name, sync_mode):
        self.table_name = table_name
        self.schema_name = 'main'
        self.sync_mode = sync_mode
        self.dependencies = []

    def get_datasources(self, settings):
        return [types.SimpleNamespace(filename='data.yaml', data=[{'id': 1}], settings={}, load=lambda: None)]


def _mapping(instance_name, schema, sync_mode='update_diff'):
    return types.SimpleNamespace(
        instance_name=instance_name, charset=None, collation=None,
        datamodel_files=['main@users.yaml'] if sync_mode else [],
        load_datamodel=lambda _: FakeDataModel('users', sync_mode),
        build_schema=lambda *_: schema)


def _existing(database_name='db', *backups):
    objects = [
        (database_name, 'table', 'users'), (database_name, 'table', 'logs'),
        (database_name, 'index', 'users_IX0'), (database_name, 'index', 'logs_IX0'),
        (database_name, 'view', 'v_users'),
        (database_name, 'procedure', 'proc'), (database_name, 'function', 'func'),
    ]
    objects += [(database_name, 'table', f'bak_users_{key}') for key in backups]
    return {'databases': [database_name], 'objects': objects, 'triggers': {(database_name, 'trg'): 'users'}}


def _create_database(db='db'):
    return f'CREATE DATABASE {db} DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'


def _create_table(name, db='db'):
    return [
        f'CREATE TABLE {db}.{name} ( `id` INT NOT NULL , CONSTRAINT {name}_PKC PRIMARY KEY (`id`))',
        f'CREATE INDEX {name}_IX0 ON {db}.{name} (`id`)',
    ]


def _recreate_table(name, db='db'):
    return [
        f'CREATE TABLE {db}.bak_{name}_{KEY} AS SELECT * FROM {db}.{name}',
        f'DROP TABLE {db}.{name}',
        *_create_table(name, db),
    ]


def _create_trigger(table_name='users', db='db'):
    return f'CREATE TRIGGER {db}.trg BEFORE INSERT ON {db}.{table_name} FOR EACH ROW SET NEW.id = NEW.id'


def _drop_trigger(db='db'):
    return f'DROP TRIGGER IF EXISTS {db}.trg'


def _create_view(db='db'):
    return f'CREATE VIEW {db}.v_users AS SELECT 1'


def _create_routines(db='db'):
    characteristics = 'NOT DETERMINISTIC READS SQL DATA SQL SECURITY DEFINER BEGIN'
    return [
        f'CREATE PROCEDURE {db}.proc() {characteristics} SELECT 1; END',
        f'CREATE FUNCTION {db}.func() RETURNS INT {characteristics} RETURN 1; END',
    ]


def _recreate_others(db='db'):
    procedure, function = _create_routines(db)
    return [
        f'DROP VIEW IF EXISTS {db}.v_users', _create_view(db),
        f'DROP PROCEDURE IF EXISTS {db}.proc', procedure,
        f'DROP FUNCTION IF EXISTS {db}.func', function,
    ]


def _create_all(db='db'):
    return [
        *_create_table('users', db), _create_trigger(db=db), *_create_table('logs', db),
        _create_view(db), *_create_routines(db),
    ]


def _insert(db='db'):
    return [f'INSERT INTO {db}.users (`id`) VALUES (:id)', "-- params: [{'id': 1}]"]


def _restore(db='db', verb='INSERT IGNORE'):
    return f'{verb} INTO {db}.users (`id`) SELECT `id` FROM {db}.bak_users_{KEY}'


def _delta(db='db', verb='INSERT IGNORE'):
    return [
        *_recreate_table('users', db), _create_trigger(db=db), *_recreate_table('logs', db),
        *_recreate_others(db), *_insert(db), _restore(db, verb),
    ]


# name: (mappings, initial server, apply options, statements of a normal run)
SCENARIOS = {
    'recreate tables and restore': (
        [_mapping('db', _schema())], _existing(), {'all': 'delta'},
        _delta()),
    'recreate tables and restore with replace': (
        [_mapping('db', _schema(), 'replace')], _existing(), {'all': 'delta'},
        _delta(verb='REPLACE')),
    'recreate one table': (
        [_mapping('db', _schema())], _existing(), {'target': 'users'},
        [*_recreate_table('users'), _create_trigger(), *_insert(), _restore()]),
    'create one table': (
        [_mapping('db', _schema())], {'databases': ['db']}, {'target': 'users'},
        [*_create_table('users'), _create_trigger(), *_insert()]),
    'drop database': (
        [_mapping('db', _schema())], _existing('db', KEY), {'all': 'drop'},
        ['DROP DATABASE db', _create_database(), *_create_all(), *_insert()]),
    'create database': (
        [_mapping('db', _schema())], {}, {'all': 'delta'},
        [_create_database(), *_create_all(), *_insert()]),
    'databases are independent': (
        [_mapping('new', _schema()), _mapping('db', _schema())], _existing(), {'all': 'delta'},
        [_create_database('new'), *_create_all('new'), *_insert('new'), *_delta()]),
    'mappings share a database': (
        [_mapping('db', _schema(), None), _mapping('db', _schema(), None)], {}, {'all': 'delta'},
        [
            _create_database(), *_create_all(),
            *_recreate_table('users'), _create_trigger(), *_recreate_table('logs'), *_recreate_others(),
        ]),
    'mappings drop a shared database': (
        [_mapping('db', _schema(), None), _mapping('db', _schema(), None)], _existing(), {'all': 'drop'},
        ['DROP DATABASE db', _create_database(), *_create_all(), 'DROP DATABASE db', _create_database(), *_create_all()]),
    'trigger moved to the recreated table': (
        [_mapping('db', _schema(), None)],
        {**_existing(), 'triggers': {('db', 'trg'): 'logs'}}, {'target': 'users'},
        [*_recreate_table('users'), _drop_trigger(), _create_trigger()]),
    'trigger moved away from the recreated table': (
        [_mapping('db', _schema('logs'), None)], _existing(), {'target': 'users'},
        _recreate_table('users')),
    'trigger moved to another table': (
        [_mapping('db', _schema('logs'), None)], _existing(), {'all': 'delta'},
        [*_recreate_table('users'), *_recreate_table('logs'), _create_trigger('logs'), *_recreate_others()]),
    'restore backup without datamodel': (
        [_mapping('db', _schema(), None)], _existing(), {'target': 'users', 'restore_backup': True},
        [*_recreate_table('users'), _create_trigger(), _restore()]),
    'restore only from an existing backup': (
        [_mapping('db', _schema())], _existing('db', KEY), {'all': 'delta', 'restore_only': True},
        [*_insert(), _restore()]),
    'restore only without the backup of the key': (
        [_mapping('db', _schema())], _existing('db', OTHER_KEY), {'all': 'delta', 'restore_only': True},
        _insert()),
    'drop_create is not restored': (
        [_mapping('db', _schema(), 'drop_create')], _existing(), {'target': 'users'},
        [*_recreate_table('users'), _create_trigger(), *_insert()]),
    'no restore': (
        [_mapping('db', _schema())], _existing(), {'target': 'users', 'no_restore': True},
        [*_recreate_table('users'), _create_trigger()]),
    'index only': (
        [_mapping('db', _schema())], _existing(), {'target': 'users', 'index_only': True},
        ['DROP INDEX users_IX0 ON db.users', 'CREATE INDEX users_IX0 ON db.users (`id`)']),
}


class ApplyTestCase(unittest.TestCase):

    def apply(self, server, mappings, dryrun=False, **options):
        """Run apply and return the lines engine printed."""
        environ = types.SimpleNamespace(deployments={'local': 'url'}, databases=mappings, schemas=None, settings={})
        project = types.SimpleNamespace(envs={'dev': environ}, schemas=None)
        arguments = {'target': None, 'all': None, 'backup_key': KEY, **options}
        printed = []
        with mock.patch.object(engine, 'get_connection', server.connect), \
                mock.patch.object(engine, 'print', printed.append, create=True):
            operations.apply(project, 'dev', None, deploy='local', dryrun=dryrun, **arguments)
        return printed


class TestNormalRun(ApplyTestCase):

    def test_statements(self):
        for name, (mappings, initial, options, expected) in SCENARIOS.items():
            with self.subTest(name):
                server = FakeServer(**initial)
                self.assertEqual(self.apply(server, mappings, **options), [])
                self.assertEqual([_words(s) for s in server.statements], [_words(s) for s in expected])


class TestDryrun(ApplyTestCase):

    def test_prints_the_statements_of_a_normal_run(self):
        for name, (mappings, initial, options, _) in SCENARIOS.items():
            with self.subTest(name):
                executed = FakeServer(**initial)
                self.apply(executed, mappings, **options)

                server = FakeServer(**initial)
                printed = self.apply(server, mappings, dryrun=True, **options)

                self.assertEqual([line for line in printed if line != '-- COMMIT'], executed.statements)
                self.assertEqual(server.statements, [])
                self.assertEqual(server.commits, 0)

    def test_state_does_not_carry_over_to_the_next_run(self):
        mappings, initial, options, _ = SCENARIOS['create database']
        server = FakeServer(**initial)
        first = self.apply(server, mappings, dryrun=True, **options)
        self.assertEqual(self.apply(server, mappings, dryrun=True, **options), first)

    def test_patch_takes_precedence_over_restore(self):
        patch_sql = f'INSERT INTO db.users ( id ) SELECT id FROM db.bak_users_{KEY}'
        config = types.SimpleNamespace(name='users', columns={'id': 'id'}, where=None)
        options = {'target': 'users', 'patch': 'patch.yaml'}
        for sync_mode in ('update_diff', 'replace'):
            with self.subTest(sync_mode), mock.patch('dbgear.patch.PatchConfig.load_from_file', return_value=config):
                mappings = [_mapping('db', _schema(), sync_mode)]
                executed = FakeServer(**_existing())
                self.apply(executed, mappings, **options)
                printed = self.apply(FakeServer(**_existing()), mappings, dryrun=True, **options)

                self.assertEqual(_words(executed.statements[-1]), patch_sql)
                restores = [s for s in executed.statements if _words(s).startswith(('INSERT IGNORE ', 'REPLACE '))]
                self.assertEqual(restores, [])
                self.assertEqual([line for line in printed if line != '-- COMMIT'], executed.statements)


if __name__ == "__main__":
    unittest.main()
