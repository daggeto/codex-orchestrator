"""Run repository tests against this export/checkout, never an editable install elsewhere."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    source = ROOT / 'src'
    sys.path.insert(0, str(source))
    # Child Python commands inherit the same source ownership.
    inherited = os.environ.get('PYTHONPATH')
    os.environ['PYTHONPATH'] = str(source) + (os.pathsep + inherited if inherited else '')
    spec = importlib.util.find_spec('orchestrator')
    expected = source / 'orchestrator' / '__init__.py'
    if spec is None or spec.origin is None or Path(spec.origin).resolve() != expected.resolve():
        raise SystemExit(f'Python source mismatch: expected {expected}, found {getattr(spec, "origin", None)}')
    print(f'Python source: {spec.origin}', flush=True)
    os.chdir(ROOT)
    unittest.main(module=None, argv=[sys.argv[0], 'discover', '-s', 'tests', '-v', *sys.argv[1:]])


if __name__ == '__main__':
    main()
