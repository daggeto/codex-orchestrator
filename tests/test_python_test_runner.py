"""The catalog runner must bind tests to their own source, including git exports."""
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('python_test_runner', ROOT / 'scripts' / 'run_python_tests.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class PythonTestRunnerTests(unittest.TestCase):
    def test_source_precedes_inherited_checkout_and_discovery_arguments_are_preserved(self):
        source = str(ROOT / 'src')
        with patch.object(sys, 'path', list(sys.path)), \
             patch.object(sys, 'argv', ['runner', '-p', 'test_api*.py']), \
             patch.dict(os.environ, {'PYTHONPATH': '/other/checkout/src'}), \
             patch.object(runner.os, 'chdir') as chdir, \
             patch.object(runner.importlib.util, 'find_spec', return_value=SimpleNamespace(origin=source + '/orchestrator/__init__.py')), \
             patch.object(runner.unittest, 'main') as discover:
            runner.main()
            self.assertEqual(sys.path[0], source)
            self.assertEqual(os.environ['PYTHONPATH'].split(os.pathsep), [source, '/other/checkout/src'])
            chdir.assert_called_once_with(ROOT)
            discover.assert_called_once_with(module=None, argv=['runner', 'discover', '-s', 'tests', '-v', '-p', 'test_api*.py'])

    def test_wrong_import_origin_refuses_discovery(self):
        with patch.object(sys, 'path', list(sys.path)), patch.dict(os.environ), \
             patch.object(runner.os, 'chdir'), \
             patch.object(runner.importlib.util, 'find_spec', return_value=SimpleNamespace(origin='/other/orchestrator/__init__.py')), \
             patch.object(runner.unittest, 'main') as discover:
            with self.assertRaisesRegex(SystemExit, 'Python source mismatch'):
                runner.main()
            discover.assert_not_called()
