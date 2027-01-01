"""Database trigger operations."""

from . import engine
from .templates.mysql import template_engine
from ..models.trigger import Trigger


def is_exist(conn, env: str, trigger: Trigger):
    """Check if trigger exists"""
    sql = template_engine.render('mysql_check_trigger_exists')
    result = engine.select_one(conn, sql, {'env': env, 'trigger_name': trigger.trigger_name})
    return result is not None


def get_table_name(conn, env: str, trigger: Trigger):
    """Return the table the trigger is attached to, or None if the trigger does not exist"""
    sql = template_engine.render('mysql_get_trigger_table')
    result = engine.select_one(conn, sql, {'env': env, 'trigger_name': trigger.trigger_name})
    return result['EVENT_OBJECT_TABLE'] if result else None


def drop(conn, env: str, trigger: Trigger, dryrun=False):
    """Drop trigger"""
    sql = template_engine.render('mysql_drop_trigger', env=env, trigger_name=trigger.trigger_name)
    engine.execute(conn, sql, dryrun=dryrun)


def create(conn, env: str, trigger: Trigger, dryrun=False):
    """Create trigger"""
    sql = template_engine.render('mysql_create_trigger', env=env, trigger=trigger)
    engine.execute(conn, sql, dryrun=dryrun)
