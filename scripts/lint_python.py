"""Fail on Python mistakes that crash at runtime, such as undefined names.

Runs pyflakes over the given paths (src and scripts by default). Errors that
would raise when the code runs fail the check: undefined names, syntax errors,
names used before assignment and similar. Style warnings such as unused imports
are counted but do not fail; pass --all to print them too.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# pyflakes message classes that mean the code fails when it runs.
FATAL = {
    "UndefinedName", "UndefinedLocal", "UndefinedExport", "DuplicateArgument",
    "ReturnOutsideFunction", "YieldOutsideFunction", "ContinueOutsideLoop", "BreakOutsideLoop",
    "DefaultExceptNotLast", "TwoStarredExpressions", "TooManyExpressionsInStarredAssignment",
    "PercentFormatInvalidFormat", "PercentFormatMixedPositionalAndNamed", "PercentFormatUnsupportedFormatCharacter",
    "StringDotFormatInvalidFormat", "ForwardAnnotationSyntaxError",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", default=["src", "scripts"])
    parser.add_argument("--all", action="store_true", help="also print warnings that do not fail the check")
    args = parser.parse_args()
    try:
        from pyflakes import api, reporter
    except ImportError:
        print("pyflakes is not installed. Run make install.", file=sys.stderr)
        return 2

    errors: list[str] = []
    warnings: list[str] = []

    class Collect(reporter.Reporter):
        def __init__(self):
            super().__init__(sys.stdout, sys.stderr)

        def unexpectedError(self, filename, message):
            errors.append(f"{filename}: {message}")

        def syntaxError(self, filename, message, lineno, offset, text):
            errors.append(f"{filename}:{lineno}: syntax error: {message}")

        def flake(self, message):
            line = str(message)
            (errors if type(message).__name__ in FATAL else warnings).append(line)

    collect = Collect()
    for path in args.paths:
        target = Path(path) if Path(path).is_absolute() else ROOT / path
        files = sorted(target.rglob("*.py")) if target.is_dir() else [target]
        for file in files:
            if "node_modules" in file.parts or "__pycache__" in file.parts:
                continue
            api.checkPath(str(file), collect)

    def show(line: str) -> str:
        return line.removeprefix(str(ROOT) + "/")

    for line in errors:
        print(show(line))
    if args.all:
        for line in warnings:
            print(show(line))
    if errors:
        print(f"Python lint failed: {len(errors)} error(s) that would fail at runtime.", file=sys.stderr)
        return 1
    print(f"Python lint passed ({len(warnings)} warning(s); make lint-python ARGS='--all' lists them).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
