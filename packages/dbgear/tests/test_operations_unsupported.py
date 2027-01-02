"""`apply` must reject definitions that MySQL cannot execute before it changes any database.

The project is read from real files. Only the database server is replaced, by
the in-memory one of test_operations_dryrun.
"""
import unittest

from dbgear import operations

from test_operations_preflight import ProjectTestCase, _column

INSTEAD_OF = {'displayName': 'v', 'tableName': 'a', 'timing': 'INSTEAD OF', 'event': 'INSERT', 'body': 'SET @x = 1;'}


def _table(**index):
    table = {'displayName': 'a', 'columns': [_column('id', 'INT'), _column('name', 'TEXT')]}
    if index:
        table['indexes'] = [{'columns': ['name'], **index}]
    return table


class UnsupportedDefinitionTestCase(ProjectTestCase):
    """db1 uses the valid schema `main`, and db2, applied after it, uses the schema `other`."""

    def setUp(self):
        super().setUp()
        self.write_schemas({'tables': {'a': _table()}})
        self.add_mapping('db1')
        self.write('dev/db2/_mapping.yaml', {'description': 'db2', 'schemas': ['other'], 'deploy': True})
        for database in ('db1', 'db2'):
            self.add_model(database, 'a', [{'id': 1, 'name': 'x'}])

    def write_schemas(self, other, main=None):
        self.write('schema.yaml', {'schemas': {'main': main or {'tables': {'a': _table()}}, 'other': other}})

    def add_existing(self):
        for database in ('db1', 'db2'):
            self.add_tables(database, 'a')
            self.server.objects.add((database, 'index', 'a_IX0'))

    def error(self, **options):
        """Apply must stop without changing anything. Returns the error message."""
        with self.assertRaises(operations.ApplyPreflightError) as context:
            self.apply(**options)
        self.assertEqual(self.server.statements, [])
        self.assertEqual(self.server.commits, 0)
        return str(context.exception)


class TestUnsupportedDefinitions(UnsupportedDefinitionTestCase):

    def test_instead_of_trigger(self):
        for timing in ('INSTEAD OF', 'instead  of', ' Instead\tOf '):
            with self.subTest(timing=timing):
                self.write_schemas({'tables': {'a': _table()}, 'triggers': {'a_io': {**INSTEAD_OF, 'timing': timing}}})
                message = self.error(all='drop')
                self.assertIn('db2: trigger a_io: timing INSTEAD OF', message)

    def test_partial_index(self):
        for index, name in (({'indexName': 'ix_name'}, 'ix_name'), ({'indexName': ''}, 'a_IX0')):
            with self.subTest(name=name):
                self.write_schemas({'tables': {'a': _table(partialCondition='id > 0', **index)}})
                message = self.error(all='drop')
                self.assertIn(f'db2: table a: index {name}: partial_condition', message)

    def test_reports_every_violation(self):
        self.write_schemas({
            'tables': {
                'a': _table(indexName='ix_a', partialCondition='id > 0'),
                'b': _table(indexName='ix_b', partialCondition='id > 1'),
            },
            'triggers': {'a_io': INSTEAD_OF, 'b_io': {**INSTEAD_OF, 'tableName': 'b'}},
        })

        message = self.error(all='drop')

        self.assertIn('4 definition(s)', message)
        for place in ('trigger a_io', 'trigger b_io', 'table a: index ix_a', 'table b: index ix_b'):
            self.assertIn(place, message)

    def test_every_mode_stops_before_the_first_database(self):
        violations = {
            'trigger': {'tables': {'a': _table()}, 'triggers': {'a_io': INSTEAD_OF}},
            'index': {'tables': {'a': _table(indexName='ix', partialCondition='id > 0')}},
        }
        modes = (
            {'all': 'drop'}, {'all': 'delta'}, {'target': 'a'}, {'target': 'a', 'index_only': True},
            {'all': 'drop', 'no_restore': True}, {'target': 'a', 'restore_only': True},
        )
        for existing in (False, True):
            if existing:
                self.add_existing()
            for kind, schema in violations.items():
                self.write_schemas(schema)
                for options in modes:
                    for dryrun in (False, True):
                        with self.subTest(existing=existing, kind=kind, dryrun=dryrun, **options):
                            self.error(dryrun=dryrun, **options)

    def test_checks_definitions_other_than_the_target(self):
        self.write_schemas({
            'tables': {'a': _table(), 'b': _table(indexName='ix_b', partialCondition='id > 0')},
            'triggers': {'b_io': {**INSTEAD_OF, 'tableName': 'b'}},
        })

        for options in ({}, {'index_only': True}, {'dryrun': True}):
            with self.subTest(**options):
                message = self.error(database='db2', target='a', **options)
                self.assertIn('trigger b_io', message)
                self.assertIn('index ix_b', message)

    def test_database_excluded_by_option_is_not_checked(self):
        self.write_schemas(
            {'tables': {'a': _table(indexName='ix', partialCondition='id > 0')}, 'triggers': {'a_io': INSTEAD_OF}},
            main={'tables': {'a': _table(indexName='ix')}})
        self.add_existing()

        for options in ({}, {'index_only': True}):
            with self.subTest(**options):
                self.server.statements.clear()
                self.apply(database='db1', target='a', **options)
                self.assertTrue(any(sql.split()[0] == 'CREATE' for sql in self.server.statements))
                self.assertFalse(any('db2' in sql for sql in self.server.statements))

    def test_environment_override_is_checked_after_merging(self):
        self.write_schemas({'tables': {'a': _table(indexName='ix', partialCondition='id > 0')}})
        self.write('dev/schema.yaml', {'schemas': {'other': {'tables': {'a': _table(indexName='ix')}}}})

        self.apply(all='drop')

        self.assertIn('INDEX ix ON db2.a', ' '.join(' '.join(self.server.statements).split()))

    def test_conditional_trigger_is_applied_after_its_table(self):
        trigger = {**INSTEAD_OF, 'timing': 'BEFORE', 'condition': 'NEW.id > 0', 'body': 'SET NEW.name = "x"'}
        self.write_schemas({'tables': {'a': _table()}, 'triggers': {'a_bi': trigger}})

        self.apply(all='drop')

        created = [' '.join(sql.split()) for sql in self.server.statements if sql.split()[:2] != ['--', 'params:']]
        table = next(i for i, sql in enumerate(created) if sql.startswith('CREATE TABLE db2.a'))
        self.assertEqual(
            created[table + 1],
            'CREATE TRIGGER db2.a_bi BEFORE INSERT ON db2.a FOR EACH ROW '
            'BEGIN IF (NEW.id > 0) THEN SET NEW.name = "x"; END IF; END')


if __name__ == "__main__":
    unittest.main()
