"""Documentation quality gate: docstring coverage, style and consistency.

Runs the same checks that were applied by hand during the docstring review,
so a regression fails here instead of being rediscovered in a later review:

- coverage (interrogate): share of modules, classes and functions with a
  docstring, measured over the production packages,
- style (pydocstyle, Google convention): malformed sections, missing blank
  line after the summary, summary without terminal punctuation. D212 is
  ignored on purpose - the project starts multi-line summaries on the line
  after the opening quotes,
- consistency: every name listed under Args exists in the signature, a
  parameter type is never repeated in the docstring when the signature is
  annotated, and a documented parameter is never left without a description.

The consistency check is AST-based and needs no third-party tool. The
coverage/style checks are skipped when their tool is not installed (they
live in requirements-test.txt).

@file test_docstrings.py
@copyright SPDX-FileCopyrightText: Copyright 2026 by Michal Protasowicki
@license SPDX-License-Identifier: MIT
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PACKAGES = ['gui', 'vscp', 'hil', 'phy', 'tools']
# Legacy/ported code excluded from the consistency scan (see docs review):
# expl/ is an old C++ port, test.py an unnamed helper at the repo root.
EXCLUDED_PARTS = {'expl', '__pycache__', '.venv', '.pytest_cache', '.ruff_cache'}
MIN_COVERAGE = 88.0
# Style codes that are project conventions, not defects.
PYDOCSTYLE_IGNORED = {'D212'}

SECTION_START = re.compile(r'^\s*(Args|Arguments|Parameters):\s*$')
SECTION_END = re.compile(
    r'^\s*(Returns?|Raises?|Yields?|Example|Note|Attributes?):\s*$')
ENTRY = re.compile(r'^(\s+)(\*{0,2})(\w+)\s*(?:\(([^)]*)\))?\s*:\s*(.*)$')


def _production_files() -> list[Path]:
    """Python files of the production packages, excluding legacy code."""
    files = []
    for package in PACKAGES:
        for path in (REPO / package).rglob('*.py'):
            if EXCLUDED_PARTS & set(path.relative_to(REPO).parts):
                continue
            if 'tests' in path.relative_to(REPO).parts:
                continue
            files.append(path)
    return sorted(files)


def _functions_with_docstrings():
    """Yields (path, node, docstring) for every documented function."""
    for path in _production_files():
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError as exc:
            pytest.fail(f'{path.relative_to(REPO)} does not parse: {exc}')
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node)
                if doc:
                    yield path, node, doc


def _param_names(node) -> list[str]:
    """All declared parameter names except self."""
    args = node.args
    names = [a.arg for a in args.args + args.kwonlyargs]
    if args.vararg:
        names.append(args.vararg.arg)
    if args.kwarg:
        names.append(args.kwarg.arg)
    return [n for n in names if n != 'self']


def _documented_entries(doc: str):
    """Yields (name, type_text, description) for each Args entry.

    Entry lines share one indentation; deeper lines are continuations of
    the previous description (e.g. "False: releasing after a drag ...")
    and are not entries themselves.
    """
    in_args = False
    entry_indent = None
    for line in doc.splitlines():
        if SECTION_START.match(line):
            in_args = True
            entry_indent = None
            continue
        if in_args and SECTION_END.match(line):
            in_args = False
            continue
        if not in_args:
            continue
        indent = len(line) - len(line.lstrip())
        match = ENTRY.match(line)
        if match is None:
            continue
        if entry_indent is None:
            entry_indent = indent
        if indent == entry_indent:
            yield (match.group(3), match.group(4), match.group(5))


def _run_tool(module: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-m', module, *args],
                          cwd=REPO, capture_output=True, text=True)


def test_args_entries_match_signature():
    """Every Args entry names an existing parameter (no stale names)."""
    problems = []
    for path, node, doc in _functions_with_docstrings():
        params = set(_param_names(node))
        for name, _type, _desc in _documented_entries(doc):
            if name not in params:
                problems.append(f'{path.relative_to(REPO)}:{node.lineno} '
                                f'{node.name}: Args entry {name!r} is not a '
                                f'parameter')
    assert not problems, '\n'.join(problems)


def test_no_type_repeated_for_annotated_param():
    """Convention A: the type lives in the signature, not in the docstring."""
    problems = []
    for path, node, doc in _functions_with_docstrings():
        annotated = {a.arg for a in node.args.args + node.args.kwonlyargs
                     if a.annotation is not None}
        for name, type_text, _desc in _documented_entries(doc):
            if type_text and name in annotated:
                problems.append(f'{path.relative_to(REPO)}:{node.lineno} '
                                f'{node.name}: {name!r} repeats the annotated '
                                f'type ({type_text!r}) in the docstring')
    assert not problems, '\n'.join(problems)


def test_args_entries_have_description():
    """A documented parameter always carries a description."""
    problems = []
    for path, node, doc in _functions_with_docstrings():
        for name, _type, desc in _documented_entries(doc):
            if not desc.strip():
                problems.append(f'{path.relative_to(REPO)}:{node.lineno} '
                                f'{node.name}: {name!r} has no description')
    assert not problems, '\n'.join(problems)


def test_interrogate_coverage():
    """Docstring coverage of the production packages stays above the floor."""
    result = _run_tool('interrogate', PACKAGES)
    if 'No module named' in result.stderr:
        pytest.skip('interrogate not installed (requirements-test.txt)')
    output = result.stdout + result.stderr
    match = re.search(r'actual:\s*([\d.]+)%', output)
    assert match, f'unexpected interrogate output: {output!r}'
    actual = float(match.group(1))
    assert actual >= MIN_COVERAGE, \
        f'docstring coverage dropped to {actual}% (floor {MIN_COVERAGE}%): {output.strip()}'
    assert 0 == result.returncode, output.strip()


def test_pydocstyle_google_convention():
    """No style defects left beyond the project's documented conventions."""
    result = _run_tool('pydocstyle',
                       ['--convention=google', '--add-ignore=D212',
                        *PACKAGES])
    if 'No module named' in result.stderr:
        pytest.skip('pydocstyle not installed (requirements-test.txt)')
    failures = []
    for line in result.stdout.splitlines():
        match = re.search(r'\b(D\d{3})\b', line)
        if match and match.group(1) not in PYDOCSTYLE_IGNORED:
            failures.append(line.strip())
    assert not failures, '\n'.join(failures)
