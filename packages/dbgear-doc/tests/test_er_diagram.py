import unittest

from dbgear.models.relation import EntityInfo, Relation
from dbgear.models.table import Table

from dbgear_doc.er_diagram import collect_related_tables


DIRECTIONS = ('references', 'referenced_by')


def make_tables(edges, order=None):
    """
    Build an ``all_tables`` index from ``(source_qkey, target_qkey)`` edges.

    Relations keep the order of ``edges``; tables keep the order of ``order``.
    """
    if order is None:
        order = list(dict.fromkeys(qkey for edge in edges for qkey in edge))

    tables = {}
    for qkey in order:
        relations = [
            Relation(
                target=EntityInfo(schema_name=target.split('.')[0], table_name=target.split('.')[1]),
                bind_columns=[]
            )
            for source, target in edges if source == qkey
        ]
        tables[qkey] = Table(table_name=qkey.split('.')[1], display_name=qkey, relations=relations)
    return tables


def make_directed_tables(direction, edges, order=None):
    """Build tables so that searching in ``direction`` walks along ``edges``."""
    if direction == 'referenced_by':
        edges = [(target, source) for source, target in edges]
    return make_tables(edges, order)


def keys(names):
    return {f's.{name}' for name in names}


# A -> B, A -> C, B -> C, C -> D, D -> E
SHORTCUT_EDGES = [('s.A', 's.B'), ('s.A', 's.C'), ('s.B', 's.C'), ('s.C', 's.D'), ('s.D', 's.E')]
SHORTCUT_EXPECTED = {1: 'ABC', 2: 'ABCD', 3: 'ABCDE'}


class CollectRelatedTablesTest(unittest.TestCase):

    def test_references_independent_of_relation_order(self):
        swapped = [SHORTCUT_EDGES[1], SHORTCUT_EDGES[0]] + SHORTCUT_EDGES[2:]
        for edges in (SHORTCUT_EDGES, swapped):
            tables = make_tables(edges)
            for level, expected in SHORTCUT_EXPECTED.items():
                with self.subTest(first=edges[0][1], level=level):
                    result = collect_related_tables(tables, 's.A', 'references', level)
                    self.assertEqual(result, keys(expected))

    def test_referenced_by_independent_of_table_order(self):
        for order in ('ABCDE', 'ACBDE'):
            tables = make_directed_tables('referenced_by', SHORTCUT_EDGES, [f's.{name}' for name in order])
            for level, expected in SHORTCUT_EXPECTED.items():
                with self.subTest(order=order, level=level):
                    result = collect_related_tables(tables, 's.A', 'referenced_by', level)
                    self.assertEqual(result, keys(expected))

    def test_self_reference_and_cycle(self):
        # A -> A, A -> B -> C -> D -> A
        edges = [('s.A', 's.A'), ('s.A', 's.B'), ('s.B', 's.C'), ('s.C', 's.D'), ('s.D', 's.A')]
        expected_by_level = {1: 'AB', 2: 'ABC', 3: 'ABCD', 10: 'ABCD'}
        for direction in DIRECTIONS:
            tables = make_directed_tables(direction, edges)
            for level, expected in expected_by_level.items():
                with self.subTest(direction=direction, level=level):
                    result = collect_related_tables(tables, 's.A', direction, level)
                    self.assertEqual(result, keys(expected))

    def test_negative_and_zero_level(self):
        for direction in DIRECTIONS:
            tables = make_directed_tables(direction, SHORTCUT_EDGES)
            for level, expected in ((-1, ''), (0, 'A')):
                with self.subTest(direction=direction, level=level):
                    self.assertEqual(collect_related_tables(tables, 's.A', direction, level), keys(expected))

                    visited = {'s.X'}
                    result = collect_related_tables(tables, 's.A', direction, level, visited)
                    self.assertIs(result, visited)
                    self.assertEqual(result, keys(expected + 'X'))

    def test_passed_visited_is_updated_in_place(self):
        for direction in DIRECTIONS:
            tables = make_directed_tables(direction, SHORTCUT_EDGES)

            with self.subTest(direction=direction, case='empty'):
                visited = set()
                result = collect_related_tables(tables, 's.A', direction, 2, visited)
                self.assertIs(result, visited)
                self.assertEqual(result, keys('ABCD'))

            with self.subTest(direction=direction, case='visited start'):
                visited = keys('AX')
                result = collect_related_tables(tables, 's.A', direction, 3, visited)
                self.assertIs(result, visited)
                self.assertEqual(result, keys('AX'))

            with self.subTest(direction=direction, case='visited intermediate'):
                # C is already visited, so D and E are not reachable through it.
                visited = keys('CX')
                result = collect_related_tables(tables, 's.A', direction, 3, visited)
                self.assertIs(result, visited)
                self.assertEqual(result, keys('ABCX'))

    def test_cross_schema_tables_with_same_name(self):
        edges = [
            ('main.users', 'audit.users'),
            ('audit.users', 'audit.logs'),
            ('main.logs', 'main.roles'),
        ]
        for direction in DIRECTIONS:
            with self.subTest(direction=direction):
                tables = make_directed_tables(direction, edges)
                result = collect_related_tables(tables, 'main.users', direction, 5)
                self.assertEqual(result, {'main.users', 'audit.users', 'audit.logs'})

    def test_missing_reference_target_is_excluded(self):
        edges = [('s.A', 's.missing'), ('s.A', 's.B')]
        tables = make_tables(edges, ['s.A', 's.B'])
        self.assertEqual(collect_related_tables(tables, 's.A', 'references', 2), keys('AB'))
        self.assertEqual(collect_related_tables(tables, 's.B', 'referenced_by', 2), keys('AB'))

    def test_missing_start_table_is_not_expanded(self):
        tables = make_tables([('s.A', 's.missing')], ['s.A'])
        for direction in DIRECTIONS:
            with self.subTest(direction=direction):
                result = collect_related_tables(tables, 's.missing', direction, 2)
                self.assertEqual(result, {'s.missing'})


if __name__ == '__main__':
    unittest.main()
