"""Exit code tests for the dbgear CLI.

Each case runs the CLI in a child process the same way the console script
does (``sys.exit(execute())``), with project loading, database apply and
plugin discovery replaced by stubs.
"""
import os
import subprocess
import sys
import textwrap
import unittest

PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RUNNER = textwrap.dedent('''
    import os
    import sys
    import types
    from unittest import mock

    import dbgear.main as main
    import dbgear.operations as operations
    from dbgear.models.project import Project

    def fake_apply(*args, **kwargs):
        print('APPLY_CALLED', file=sys.stderr)
        if os.environ.get('STUB_APPLY_RAISE'):
            raise RuntimeError('stub apply failure')

    plugin = types.SimpleNamespace()

    def register_commands(sub):
        sub.add_parser('stubcmd')
        return ['stubcmd']

    def plugin_execute(args, project):
        value = os.environ.get('STUB_PLUGIN_RESULT', 'none')
        return {'true': True, 'false': False, 'none': None}[value]

    plugin.register_commands = register_commands
    plugin.execute = plugin_execute
    ep = types.SimpleNamespace(name='stub', load=lambda: plugin)

    with mock.patch.object(Project, 'load', return_value=object()), \\
            mock.patch.object(operations, 'apply', side_effect=fake_apply), \\
            mock.patch.object(main, 'entry_points', return_value=[ep]):
        sys.argv = ['dbgear'] + sys.argv[1:]
        sys.exit(main.execute())
''')


def run_cli(*args, env=None):
    child_env = dict(os.environ)
    child_env['PYTHONPATH'] = PACKAGE_ROOT + os.pathsep + child_env.get('PYTHONPATH', '')
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, '-c', RUNNER, *args],
        cwd=PACKAGE_ROOT,
        env=child_env,
        capture_output=True,
        text=True,
    )


class TestApplyValidationExitCode(unittest.TestCase):

    def assert_validation_failure(self, args, message):
        result = run_cli('apply', 'dep', 'env', *args)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('APPLY_CALLED', result.stderr)

    def test_no_target(self):
        self.assert_validation_failure([], 'please specify --target or --all')

    def test_backup_key_without_restore_only(self):
        self.assert_validation_failure(
            ['--target', 't1', '--backup-key', '20250101000000'],
            '--backup-key can only be used with --restore-only')

    def test_backup_key_bad_format(self):
        self.assert_validation_failure(
            ['--target', 't1', '--restore-only', '--backup-key', '2025'],
            '--backup-key must be in YYYYMMDDHHMMSS format')

    def test_index_only_with_all(self):
        self.assert_validation_failure(
            ['--all', 'drop', '--index-only'],
            '--index-only cannot be used with --all')

    def test_index_only_empty_target(self):
        self.assert_validation_failure(
            ['--target', '', '--index-only'],
            '--index-only requires --target to specify a table')

    def test_restore_backup_with_all(self):
        self.assert_validation_failure(
            ['--all', 'drop', '--restore-backup'],
            '--restore-backup cannot be used with --all')

    def test_restore_backup_empty_target(self):
        self.assert_validation_failure(
            ['--target', '', '--restore-backup'],
            '--restore-backup requires --target to specify a table')


class TestSuccessExitCode(unittest.TestCase):

    def test_apply_success(self):
        result = run_cli('apply', 'dep', 'env', '--target', 't1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('APPLY_CALLED', result.stderr)

    def test_no_subcommand_prints_help(self):
        result = run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('usage: dbgear', result.stdout)


class TestPluginExitCode(unittest.TestCase):

    def run_plugin(self, value):
        return run_cli('stubcmd', env={'STUB_PLUGIN_RESULT': value})

    def test_plugin_false(self):
        result = self.run_plugin('false')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_plugin_true(self):
        self.assertEqual(self.run_plugin('true').returncode, 0)

    def test_plugin_none(self):
        self.assertEqual(self.run_plugin('none').returncode, 0)


class TestUnchangedExitCode(unittest.TestCase):

    def test_argparse_error_keeps_2(self):
        result = run_cli('apply', 'dep')
        self.assertEqual(result.returncode, 2)
        self.assertIn('error:', result.stderr)

    def test_unhandled_exception_keeps_traceback(self):
        result = run_cli('apply', 'dep', 'env', '--target', 't1',
                         env={'STUB_APPLY_RAISE': '1'})
        self.assertEqual(result.returncode, 1)
        self.assertIn('Traceback', result.stderr)
        self.assertIn('RuntimeError: stub apply failure', result.stderr)


if __name__ == '__main__':
    unittest.main()
