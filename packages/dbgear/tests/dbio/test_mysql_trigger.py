"""CREATE TRIGGER for MySQL, which has no WHEN clause."""
import unittest

from dbgear.dbio.templates.mysql import template_engine
from dbgear.models.trigger import Trigger

HEADER = '\nCREATE TRIGGER env.users_bi\nBEFORE INSERT ON env.users\nFOR EACH ROW\n'
CONDITION = 'NEW.id > 0'


def _render(body, condition=None):
    trigger = Trigger(
        trigger_name='users_bi', display_name='users_bi', table_name='users',
        timing='BEFORE', event='INSERT', condition=condition, body=body)
    return template_engine.render('mysql_create_trigger', env='env', trigger=trigger)


def _wrapped(body):
    return f'{HEADER}BEGIN\n  IF ({CONDITION}) THEN\n    {body}\n  END IF;\nEND'


class TestConditionalTrigger(unittest.TestCase):

    def test_body_is_wrapped_in_if(self):
        self.assertEqual(_render('SET NEW.a = 1;', CONDITION), _wrapped('SET NEW.a = 1;'))

    def test_single_statement_ends_with_one_semicolon(self):
        for body in ('SET NEW.a = 1', 'SET NEW.a = 1;'):
            for tail in ('', ' ', '\n', ' \n\n', '\r\n'):
                with self.subTest(body=body + tail):
                    self.assertEqual(_render(body + tail, CONDITION), _wrapped('SET NEW.a = 1;'))

    def test_compound_statement_stays_inside_if(self):
        body = 'BEGIN\n  SET NEW.a = 1;\n  SET NEW.b = 2;\nEND'

        self.assertEqual(_render(body + '\n', CONDITION), _wrapped(body + ';'))


class TestTriggerWithoutCondition(unittest.TestCase):

    def test_body_is_not_changed(self):
        for body in ('SET NEW.a = 1', 'SET NEW.a = 1;', 'BEGIN\n  SET NEW.a = 1;\nEND', '  SET NEW.a = 1  '):
            for condition in (None, ''):
                with self.subTest(body=body, condition=condition):
                    self.assertEqual(_render(body, condition), HEADER + body)


if __name__ == '__main__':
    unittest.main()
