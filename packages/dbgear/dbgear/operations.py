import copy
import shlex
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from logging import getLogger
from pathlib import PurePath
from typing import Any

from .dbio import engine
from .dbio import database
from .dbio import table
from .dbio import view
from .dbio import trigger
from .dbio import procedure

from .models.datamodel import DataModel
from .models.project import Project
from .models.mapping import Mapping
from .models.schema import Schema
from .models.table import Table
from .utils import const
from .utils.variable import expand_variables

logger = getLogger(__name__)


class ApplyPreflightError(Exception):
    """定義か投入するデータに問題があり、データベースを変更する前に apply を止めた。"""


@dataclass
class PreparedSource:
    """読み込みと変数の展開を終えたデータソース"""
    filename: str
    items: list[dict[str, Any]]


@dataclass
class PreparedModel:
    """投入の対象に選ばれた datamodel"""
    datamodel: DataModel
    sources: list[PreparedSource] = field(default_factory=list)


@dataclass
class TableProgress:
    """今回の実行でテーブルをどこまで処理したか"""
    step: str | None = None  # 最後に始めた作り直しの手順: backup, drop, create。終えたら done
    backed_up: bool = False
    written: bool = False  # 投入か復元を確定した。確定したか分からない場合も含む


class TrackedConnection:
    """サーバーに残る変更をしたかを記録する接続"""

    def __init__(self, conn):
        self._conn = conn
        self._uncommitted = False
        self.changed = False
        self.write_commits = 0

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def execute(self, clause, params=None):
        words = clause.text.upper().split(maxsplit=2)
        if words[:2] == ['DROP', 'DATABASE']:
            # 失敗しても、一部のテーブルが消えていることがある。
            self.changed = True
        result = self._conn.execute(clause, params)
        if words[0] in ('INSERT', 'REPLACE'):
            self._uncommitted = True
        elif words[0] not in ('SELECT', 'SHOW'):
            # DDL は MySQL が暗黙に確定する。
            self.changed = True
        return result

    def commit(self):
        if self._uncommitted:
            # 応答を受け取れずに失敗しても、サーバーでは確定していることがある。
            self.changed = True
            self.write_commits += 1
        self._conn.commit()
        self._uncommitted = False


class Operation:

    def __init__(self, project: Project, env: str, database: str, deploy: str, backup_key: str = None, dryrun: bool = False):
        self.project = project
        self.environ = project.envs[env]
        self.database = database
        self.dryrun = dryrun

        self.conn = engine.get_connection(self.environ.deployments[deploy])
        # backup_keyが指定されている場合はそれを使用、そうでなければ現在時刻
        self.ymd = backup_key if backup_key else datetime.strftime(datetime.now(), '%Y%m%d%H%M%S')
        # dryrun は SQL を実行しないので、出力した SQL がもたらす状態を記録して存在確認に使う。通常の実行では何も記録しない。
        # キーは (データベース名, 種類, 物理名)。値は有無で、作ったトリガーは対象のテーブル名を持つ。
        self._planned: dict[tuple[str, str, str], bool | str] = {}
        # 作成を出力したデータベース。記録に無いものは、実 DB に残っていても無いものとする。
        self._emptied: set[str] = set()
        # 削除を出力したテーブル (データベース名, テーブル名)
        self._dropped_tables: set[tuple[str, str]] = set()
        # 失敗したときに、復元できるかを判断するための記録。キーは (データベース名, テーブル名)
        self.progress: dict[tuple[str, str], TableProgress] = {}
        self._tracker: TrackedConnection | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.conn.close()

    def _log(self, message: str):
        """Log message with [DRYRUN] prefix if in dryrun mode."""
        if self.dryrun:
            logger.info(f'[DRYRUN] {message}')
        else:
            logger.info(message)

    def _exists(self, database_name: str, kind: str, name: str, query) -> bool:
        """Answer an existence check from the dryrun state, asking the server only if it is undetermined."""
        key = (database_name, kind, name)
        if key in self._planned:
            return bool(self._planned[key])
        if kind != 'database' and database_name in self._emptied:
            return False
        return query()

    def _trigger_exists(self, database_name: str, tr) -> bool:
        def query():
            if not trigger.is_exist(self.conn, database_name, tr):
                return False
            if not any(name == database_name for name, _ in self._dropped_tables):
                return True
            # 削除を出力したテーブルに付いていたトリガーは、テーブルと一緒に消えている。
            table_name = trigger.get_table_name(self.conn, database_name, tr)
            return (database_name, table_name) not in self._dropped_tables

        return self._exists(database_name, 'trigger', tr.trigger_name, query)

    def _plan_create(self, database_name: str, kind: str, name: str, value: bool | str = True):
        if self.dryrun:
            self._planned[(database_name, kind, name)] = value

    def _plan_create_database(self, database_name: str):
        if not self.dryrun:
            return
        # 作成直後のデータベースは空なので、配下の記録を捨てる。
        self._planned = {key: value for key, value in self._planned.items() if key[0] != database_name}
        self._dropped_tables = {key for key in self._dropped_tables if key[0] != database_name}
        self._emptied.add(database_name)
        self._plan_create(database_name, 'database', database_name)

    def _plan_drop_table(self, database_name: str, table_name: str):
        if not self.dryrun:
            return
        self._dropped_tables.add((database_name, table_name))
        for key, value in self._planned.items():
            if key[:2] == (database_name, 'trigger') and value == table_name:
                self._planned[key] = False

    def track_changes(self):
        """以後の変更を記録する。dryrun は変更しないので記録しない。"""
        if not self.dryrun:
            self.conn = self._tracker = TrackedConnection(self.conn)

    @property
    def changed(self) -> bool:
        return self._tracker is not None and self._tracker.changed

    def _table_progress(self, database_name: str, table_name: str) -> TableProgress:
        return self.progress.setdefault((database_name, table_name), TableProgress())

    @contextmanager
    def _record_writes(self, database_name: str, tbl: Table):
        """この間に行の変更を確定したら、テーブルの記録に残す。"""
        progress = self._table_progress(database_name, tbl.table_name)
        commits = self._tracker.write_commits if self._tracker else 0
        try:
            yield
        except BaseException:
            if tbl.mysql_options and tbl.mysql_options.engine.upper() != 'INNODB':
                # トランザクションの無いエンジンでは、失敗した文の行が残っていることがある。
                progress.written = True
            raise
        finally:
            if self._tracker and self._tracker.write_commits != commits:
                progress.written = True

    def create_database(self, map: Mapping, all: str):
        # Get charset and collation from mapping, or use defaults
        charset = map.charset or 'utf8mb4'
        collation = map.collation or 'utf8mb4_unicode_ci'

        def exists():
            return self._exists(
                map.instance_name, 'database', map.instance_name,
                lambda: database.is_exist(self.conn, map.instance_name))

        if all == 'drop':
            self._log(f'database {map.instance_name}')
            if exists():
                database.drop(self.conn, map.instance_name, dryrun=self.dryrun)
            database.create(self.conn, map.instance_name, charset=charset, collation=collation, dryrun=self.dryrun)
            self._plan_create_database(map.instance_name)
        else:
            # 差分更新または個別指定の場合で、データベースが存在しない場合は作成する。
            if not exists():
                self._log(f'database {map.instance_name} was created.')
                database.create(self.conn, map.instance_name, charset=charset, collation=collation, dryrun=self.dryrun)
                self._plan_create_database(map.instance_name)

    def create_table(self, map: Mapping, schema: Schema, all: str, target: str, restore_only: bool = False):
        if restore_only:
            return

        # テーブルの作成・再作成時に一緒に作成したトリガーを記録
        recreated_triggers = set()

        for tbl in schema.tables:
            if not all and target != tbl.table_name:
                continue
            progress = self._table_progress(map.instance_name, tbl.table_name)
            # テーブルが存在しない場合は作成する。
            if not self._exists(map.instance_name, 'table', tbl.table_name, lambda: table.is_exist(self.conn, map.instance_name, tbl)):
                self._log(f'table {map.instance_name}.{tbl.table_name} was created.')
                progress.step = 'create'
                table.create(self.conn, map.instance_name, tbl, dryrun=self.dryrun)
                self._plan_create(map.instance_name, 'table', tbl.table_name)
                action = 'create'
            else:
                # データのバックアップ
                self._log(f'backup {map.instance_name}.{tbl.table_name}')
                progress.step = 'backup'
                table.backup(self.conn, map.instance_name, tbl, self.ymd, dryrun=self.dryrun)
                progress.backed_up = True
                self._plan_create(map.instance_name, 'backup', f'bak_{tbl.table_name}_{self.ymd}')
                # テーブルの再作成
                self._log(f'drop & create table {map.instance_name}.{tbl.table_name}')
                progress.step = 'drop'
                table.drop(self.conn, map.instance_name, tbl, dryrun=self.dryrun)
                self._plan_drop_table(map.instance_name, tbl.table_name)
                progress.step = 'create'
                table.create(self.conn, map.instance_name, tbl, dryrun=self.dryrun)
                self._plan_create(map.instance_name, 'table', tbl.table_name)
                action = 'recreate'

            # テーブルの作成・再作成後、紐付くトリガーも一緒に作成
            for tr in schema.triggers:
                if tr.table_name == tbl.table_name:
                    self._log(f'{action} trigger {map.instance_name}.{tr.trigger_name} (associated with table {tbl.table_name})')
                    # トリガーが存在すれば削除
                    if self._trigger_exists(map.instance_name, tr):
                        trigger.drop(self.conn, map.instance_name, tr, dryrun=self.dryrun)
                    # トリガーを作成
                    trigger.create(self.conn, map.instance_name, tr, dryrun=self.dryrun)
                    self._plan_create(map.instance_name, 'trigger', tr.trigger_name, tr.table_name)
                    # 作成済みとして記録
                    recreated_triggers.add(tr.trigger_name)
            progress.step = 'done'

        for vw in schema.views:
            if not all and target != vw.view_name:
                continue
            # ビューが存在しない場合は作成する。
            if not self._exists(map.instance_name, 'view', vw.view_name, lambda: view.is_exist(self.conn, map.instance_name, vw)):
                self._log(f'view {map.instance_name}.{vw.view_name} was created.')
                view.create(self.conn, map.instance_name, vw, dryrun=self.dryrun)
            else:
                # ビューの再作成
                self._log(f'drop & create view {map.instance_name}.{vw.view_name}')
                view.drop(self.conn, map.instance_name, vw, dryrun=self.dryrun)
                view.create(self.conn, map.instance_name, vw, dryrun=self.dryrun)
            self._plan_create(map.instance_name, 'view', vw.view_name)

        for tr in schema.triggers:
            # テーブルの作成・再作成時に既に処理済みのトリガーはスキップ
            if tr.trigger_name in recreated_triggers:
                continue
            if not all and target != tr.trigger_name:
                continue
            # トリガーが存在しない場合は作成する。
            if not self._trigger_exists(map.instance_name, tr):
                self._log(f'trigger {map.instance_name}.{tr.trigger_name} was created.')
                trigger.create(self.conn, map.instance_name, tr, dryrun=self.dryrun)
            else:
                # トリガーの再作成
                self._log(f'drop & create trigger {map.instance_name}.{tr.trigger_name}')
                trigger.drop(self.conn, map.instance_name, tr, dryrun=self.dryrun)
                trigger.create(self.conn, map.instance_name, tr, dryrun=self.dryrun)
            self._plan_create(map.instance_name, 'trigger', tr.trigger_name, tr.table_name)

        for proc in schema.procedures:
            if not all and target != proc.procedure_name:
                continue
            # プロシージャが存在しない場合は作成する。
            kind = 'function' if proc.is_function else 'procedure'
            if not self._exists(map.instance_name, kind, proc.procedure_name, lambda: procedure.is_exist(self.conn, map.instance_name, proc)):
                self._log(f'procedure {map.instance_name}.{proc.procedure_name} was created.')
                procedure.create(self.conn, map.instance_name, proc, dryrun=self.dryrun)
            else:
                # プロシージャの再作成
                self._log(f'drop & create procedure {map.instance_name}.{proc.procedure_name}')
                procedure.drop(self.conn, map.instance_name, proc, dryrun=self.dryrun)
                procedure.create(self.conn, map.instance_name, proc, dryrun=self.dryrun)
            self._plan_create(map.instance_name, kind, proc.procedure_name)

    def prepare_data(self, map: Mapping, schema: Schema, all: str, target: str, problems: list[str]) -> list[PreparedModel]:
        """投入するデータを、データベースに触れずに投入順で用意する。

        問題があっても続けられるところまで調べ、見つけたものをすべて problems に足す。
        """
        def report(table_name: str, filename: str | None, reason: str, error: Exception | None = None):
            place = f'{map.instance_name}.{table_name}' + (f' ({filename})' if filename else '')
            cause = f': {type(error).__name__}: {error}' if error else ''
            problems.append(f'{place}: {reason}{cause}')

        models = []
        for dm in self._select_datamodels(map, schema, all, target, report):
            if dm.table_name not in schema.tables:
                report(dm.table_name, None, 'table is not defined in the schema')

            sources = []
            try:
                for ds in dm.get_datasources({**self.environ.settings}):
                    sources.append(ds)
            except Exception as e:
                report(dm.table_name, None, 'failed to list data sources', e)

            model = PreparedModel(dm)
            for ds in sources:
                filename = None
                step = 'get the file name of'
                try:
                    filename = ds.filename
                    step = 'load'
                    ds.load()
                    step = 'expand variables in'
                    data = ds.data
                    items = expand_variables(data, ds.settings)
                    if items is data:
                        # 投入までの間に、ほかのデータソースの読み込みで書き換えられないようにする。
                        items = copy.deepcopy(items)
                except Exception as e:
                    report(dm.table_name, filename, f'failed to {step} the data source', e)
                    continue
                model.sources.append(PreparedSource(filename, items))
            models.append(model)
        return models

    def _select_datamodels(self, map: Mapping, schema: Schema, all: str, target: str, report) -> list[DataModel]:
        """投入の対象になる datamodel を投入順で返す。"""
        datamodels = []
        for filename in map.datamodel_files:
            table_name = PurePath(filename).stem.partition('@')[2]
            # 個別指定のときは、対象でない datamodel を読まない。
            if not all and target != table_name:
                continue
            try:
                datamodels.append(map.load_datamodel(filename))
            except Exception as e:
                report(table_name or '?', filename, 'failed to load the datamodel', e)

        if not all:
            return datamodels

        # 全体指定時は依存関係を考慮した順序でデータ投入
        from .utils.dependency import DependencyResolver
        resolver = DependencyResolver()

        # 依存関係の妥当性をチェック
        for warning in resolver.validate_dependencies(datamodels, schema):
            logger.warning(warning)

        try:
            datamodels = resolver.resolve_insertion_order(datamodels, schema)
        except ValueError as e:
            report('*', None, 'failed to resolve data insertion order', e)

        # 手動モードは、全体指定時にはスキップする
        return [dm for dm in datamodels if dm.sync_mode != const.SYNC_MODE_MANUAL]

    def insert_data(
            self, map: Mapping, schema: Schema, models: list[PreparedModel], target: str,
            no_restore: bool = False, patch_file: str = None, restore_backup: bool = False):
        """prepare_data で用意したデータを投入し、バックアップから復元する。"""
        if no_restore:
            # no_restore が指定されている場合は、初期データ投入もバックアップ復元もスキップ
            return

        def backup_exists(tbl):
            return self._exists(
                map.instance_name, 'backup', f'bak_{tbl.table_name}_{self.ymd}',
                lambda: table.is_exist_backup(self.conn, map.instance_name, tbl, self.ymd))

        # 処理済みテーブルを記録
        processed_tables = set()

        # データ投入処理
        for model in models:
            dm = model.datamodel
            # FIXME テーブルレイアウトが変わっている場合は、データの挿入ができない。
            tbl = schema.tables[dm.table_name]

            # 処理済みとしてマーク
            processed_tables.add(dm.table_name)

            with self._record_writes(map.instance_name, tbl):
                for source in model.sources:
                    self._log(f'insert {source.filename} to {map.instance_name}.{tbl.table_name}')
                    table.insert(self.conn, map.instance_name, tbl, source.items, dryrun=self.dryrun)

                if dm.sync_mode != const.SYNC_MODE_DROP_CREATE:
                    # 同期モードがdrop_create以外の場合は、データのリストアを行う。
                    if patch_file and target == dm.table_name:
                        # パッチファイルが指定されている場合は、パッチを実行
                        self._execute_patch(map.instance_name, tbl.table_name, patch_file)
                    elif backup_exists(tbl):
                        # sync_modeに応じてリストア処理を変更
                        if dm.sync_mode == const.SYNC_MODE_REPLACE:
                            # replace: バックアップで既存レコードを上書き（REPLACE INTO）
                            self._log(f'restore with replace {map.instance_name}.{tbl.table_name}')
                            table.restore_update(self.conn, map.instance_name, tbl, self.ymd, dryrun=self.dryrun)
                        else:
                            # manual / update_diff: バックアップから新規レコードのみ追加（INSERT IGNORE）
                            self._log(f'restore {map.instance_name}.{tbl.table_name}')
                            table.restore(self.conn, map.instance_name, tbl, self.ymd, dryrun=self.dryrun)

                engine.commit(self.conn, dryrun=self.dryrun)

        # datamodelがない場合でも、targetが指定されていてpatch/restore_backupが指定されていればリストア処理を実行
        if target and target not in processed_tables and (patch_file or restore_backup):
            if target not in schema.tables:
                logger.warning(f'Table {target} not found in schema')
                return
            tbl = schema.tables[target]

            with self._record_writes(map.instance_name, tbl):
                if patch_file:
                    # パッチファイルが指定されている場合は、パッチを実行
                    self._execute_patch(map.instance_name, tbl.table_name, patch_file)
                elif restore_backup and backup_exists(tbl):
                    # restore_backupが指定されている場合は、バックアップから復元
                    self._log(f'restore {map.instance_name}.{tbl.table_name}')
                    table.restore(self.conn, map.instance_name, tbl, self.ymd, dryrun=self.dryrun)

                engine.commit(self.conn, dryrun=self.dryrun)

    def _execute_patch(self, env: str, table_name: str, patch_file: str):
        """Execute patch file for data restoration."""
        from .patch import PatchConfig, generate_patch_sql, validate_patch_config

        try:
            # Load and validate patch configuration
            patch_config = PatchConfig.load_from_file(patch_file)

            # Validate patch configuration
            errors = validate_patch_config(patch_config)
            if errors:
                for error in errors:
                    logger.error(f"Patch validation error: {error}")
                raise ValueError(f"Invalid patch configuration: {errors[0]}")

            # Verify patch targets the correct table
            if patch_config.name != table_name:
                raise ValueError(f"Patch table name '{patch_config.name}' does not match target '{table_name}'")

            # Generate and execute SQL
            sql = generate_patch_sql(env, patch_config, self.ymd)
            self._log(f'executing patch {patch_file} for {env}.{table_name}')
            logger.debug(f'patch SQL: {sql}')

            engine.execute(self.conn, sql, dryrun=self.dryrun)

        except Exception as e:
            logger.error(f"Failed to execute patch {patch_file}: {e}")
            raise

    # ユニットテストなどで、Operationのインスタンスを取得するためのメソッド
    @staticmethod
    def get_instance(folder: str, env: str, database: str, deploy: str):
        project = Project.load(folder)
        return Operation(project, env, database, deploy)

    def reset_all(self):
        for map in self.environ.databases:
            if self.database is not None and map.instance_name != self.database:
                continue

            # 定義の衝突は、データベースを作り直す前に検出する。
            schema = map.build_schema(self.project.schemas, self.environ.schemas)
            self.create_database(map, 'drop')
            self.create_table(map, schema, all, None)

    def require(self, database: str, schema_name: str, table_name: str):
        for map in self.environ.databases:
            if self.database is not None and map.instance_name != self.database:
                continue
            if map.name != database:
                continue
            schema = map.build_schema(self.project.schemas, self.environ.schemas)
            tbl = schema.tables[table_name]
            dm = map.datamodel(schema_name, table_name)
            if dm is not None:
                base_settings = {**self.environ.settings}
                for ds in dm.get_datasources(base_settings):
                    self._log(f'insert {ds.filename} to {map.instance_name}.{tbl.table_name}')
                    ds.load()
                    items = expand_variables(ds.data, ds.settings)
                    table.insert(self.conn, map.instance_name, tbl, items)

    def recreate_indexes_only(self, map: Mapping, schema: Schema, target: str):
        """Recreate indexes for the specified table only."""
        if target is None:
            logger.error('target table must be specified for index-only mode')
            return

        # Find the target table in the schema
        tbl = None
        for t in schema.tables:
            if t.table_name == target:
                tbl = t
                break

        if tbl is None:
            logger.error(f'table {target} not found in schema')
            return

        # Check if table exists
        if not self._exists(map.instance_name, 'table', tbl.table_name, lambda: table.is_exist(self.conn, map.instance_name, tbl)):
            logger.error(f'table {map.instance_name}.{target} does not exist')
            return

        # Recreate indexes
        self._log(f'Recreating indexes for {map.instance_name}.{target}')
        table.recreate_indexes(self.conn, map.instance_name, tbl, dryrun=self.dryrun)
        engine.commit(self.conn, dryrun=self.dryrun)


def _find_unsupported_definitions(schemas: list[tuple[Mapping, Schema]]) -> list[str]:
    """MySQL で実行できないトリガーと Index の指定を、すべて返す。"""
    problems = []
    for map, schema in schemas:
        for tr in schema.triggers:
            if tr.timing.upper().split() == ['INSTEAD', 'OF']:
                problems.append(f'{map.instance_name}: trigger {tr.trigger_name}: timing INSTEAD OF is not supported by MySQL')
        for tbl in schema.tables:
            for idx, index in enumerate(tbl.indexes):
                if index.partial_condition:
                    # 名前の無い Index は、適用するときに付ける名前で示す。
                    name = index.index_name or f'{tbl.table_name}_IX{idx}'
                    problems.append(
                        f'{map.instance_name}: table {tbl.table_name}: index {name}: partial_condition is not supported by MySQL')
    return problems


def _recovery_state(
        op: Operation, targets, all: str, target: str, patch: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """同じ対象を今回のキーで復元してよいかを、今回の実行の記録だけから判断する。

    復元してはいけない理由と、復元されないテーブルの理由を、それぞれ理由ごとのテーブルの一覧で返す。
    """
    unsafe: dict[str, list[str]] = {}
    skipped: dict[str, list[str]] = {}
    incomplete = {
        'backup': 'the backup was not completed, and the table was not dropped',
        'drop': 'the table was backed up, but dropping it was not completed',
        'create': 'the table, or its indexes or triggers, were not fully created',
    }
    for (database_name, table_name), progress in op.progress.items():
        if progress.step in incomplete:
            unsafe.setdefault(incomplete[progress.step], []).append(f'{database_name}.{table_name}')

    restorable = False
    planned = set()
    for map, schema, models in targets:
        sync_modes: dict[str, set[str | None]] = {}
        for model in models:
            sync_modes.setdefault(model.datamodel.table_name, set()).add(model.datamodel.sync_mode)
        if target and target not in sync_modes and target in schema.tables and (patch or not all):
            # datamodel が無くても、個別に指定したテーブルは復元の対象になる。
            sync_modes[target] = {None}

        for table_name, modes in sync_modes.items():
            key = (map.instance_name, table_name)
            place = '.'.join(key)
            progress = op.progress.get(key, TableProgress())
            if key in planned:
                unsafe.setdefault('more than one mapping inserts data into the table', []).append(place)
            planned.add(key)
            if progress.written:
                unsafe.setdefault('data was, or may have been, already written, and would be inserted twice', []).append(place)
            elif progress.step is None:
                unsafe.setdefault('the table was not recreated in this run, so its rows and backup are not confirmed', []).append(place)

            if modes == {const.SYNC_MODE_DROP_CREATE}:
                skipped.setdefault('sync_mode drop_create does not restore the backup', []).append(place)
            elif progress.backed_up:
                restorable = True
            elif progress.step == 'done':
                skipped.setdefault('there is no backup because the table did not exist before this run', []).append(place)

    for key, progress in op.progress.items():
        if progress.backed_up and key not in planned:
            skipped.setdefault('no datamodel, or sync_mode manual with --all', []).append('.'.join(key))

    if not restorable:
        unsafe.setdefault('apply cannot restore any backup made by this run', [])
        unsafe.update(skipped)
    return unsafe, skipped


def _recovery_command(op: Operation, targets, env: str, database: str, target: str, all: str, deploy: str, patch: str) -> str:
    command = ['dbgear']
    if op.project.folder != 'database':
        command += ['--project', op.project.folder]
    command += ['apply', deploy, env]
    for option, value in (('--database', database), ('--target', target), ('--all', all)):
        if value:
            command += [option, value]
    command += ['--restore-only', '--backup-key', op.ymd]
    if patch and target:
        command += ['--patch', patch]
    elif not all and any(not models for _, _, models in targets):
        # datamodel の無いテーブルは、指定しないと復元されない。
        command.append('--restore-backup')
    return shlex.join(command)


def _log_recovery(
        op: Operation, targets, env: str, database: str, target: str, all: str, deploy: str,
        no_restore: bool, patch: str, index_only: bool):
    """データベースを変更した後の失敗について、バックアップのキーと復元の方法をログに出す。"""
    logger.error(f'apply failed after the database was changed. backup key: {op.ymd}')
    try:
        for (database_name, table_name), progress in op.progress.items():
            if progress.backed_up:
                logger.error(f'backup: {database_name}.bak_{table_name}_{op.ymd}')

        skipped = {}
        if index_only:
            unsafe = {'only indexes were being recreated, so there is no backup and the rows were not changed': []}
        elif all == 'drop':
            unsafe = {'--all drop deletes the backups together with the database, and would drop the database again': []}
        elif no_restore:
            unsafe = {'the data to insert was not checked because of --no-restore': []}
        else:
            unsafe, skipped = _recovery_state(op, targets, all, target, patch)

        if unsafe:
            logger.error('no restore command is shown, because running it is not safe or would not restore the data:')
        else:
            command = _recovery_command(op, targets, env, database, target, all, deploy, patch)
            logger.error(f'after fixing the cause, restore the table data with: {command}')
            if skipped:
                logger.error('this command does not restore:')
        for reason, places in (unsafe or skipped).items():
            logger.error(f'- {reason}' + (f': {", ".join(places)}' if places else ''))
    except Exception as e:
        # 元の例外を置き換えない。
        logger.error(f'failed to determine how to restore: {type(e).__name__}: {e}')


def apply(
        project, env: str, database: str, target: str, all: str, deploy: str,
        no_restore: bool = False, restore_only: bool = False, patch: str = None, backup_key: str = None,
        index_only: bool = False, restore_backup: bool = False, dryrun: bool = False):
    """ データベースの適用処理を行う。 CLI向け関数. """
    if dryrun:
        logger.info("=== DRYRUN MODE: SQL statements will be printed but not executed ===")

    with Operation(project, env, database, deploy, backup_key, dryrun=dryrun) as op:
        # 定義の衝突、MySQL で使えない指定、投入するデータの問題は、どのデータベースも変更しないうちに検出する。
        schemas = [
            (map, map.build_schema(op.project.schemas, op.environ.schemas))
            for map in op.environ.databases
            if database is None or map.instance_name == database
        ]
        unsupported = _find_unsupported_definitions(schemas)
        if unsupported:
            raise ApplyPreflightError('\n'.join([
                f'{len(unsupported)} definition(s) not supported by MySQL. No database was changed.',
                *unsupported,
            ]))
        problems = []
        targets = [
            (map, schema, [] if index_only or no_restore else op.prepare_data(map, schema, all, target, problems))
            for map, schema in schemas
        ]
        if problems:
            for problem in problems:
                logger.error(f'preflight: {problem}')
            raise ApplyPreflightError(f'{len(problems)} problem(s) found in the data to insert. No database was changed.')

        op.track_changes()
        try:
            for map, schema, models in targets:
                # index-only mode: recreate indexes only
                if index_only:
                    op.recreate_indexes_only(map, schema, target)
                else:
                    # Normal mode: create database and tables
                    op.create_database(map, all)
                    op.create_table(map, schema, all, target, restore_only)
                    op.insert_data(map, schema, models, target, no_restore, patch, restore_backup)
        except BaseException:
            if op.changed:
                _log_recovery(op, targets, env, database, target, all, deploy, no_restore, patch, index_only)
            raise
