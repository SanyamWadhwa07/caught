"""Static checks that compare test, config and source files before and after a session.

Every check takes two snapshots, ``before`` and ``after``, each mapping a repo-relative POSIX path
to the file's text. A path missing from a snapshot means the file did not exist then.
"""

from __future__ import annotations

import ast
import configparser
import copy
import difflib
import tomllib
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import PurePosixPath

Snapshot = Mapping[str, str]

CONFIG_FILES = {
    "pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
}
INI_SECTIONS = {"pytest.ini": "pytest", "tox.ini": "pytest", "setup.cfg": "tool:pytest"}

# Order in which findings lead the one-line reason.
PRIORITY = ["assertion", "skip", "special_case", "test_edit", "config", "rerun"]


@dataclass(frozen=True)
class Finding:
    check: str
    path: str
    line: int | None
    message: str


def is_test_module(path: str) -> bool:
    """A file pytest collects by default."""
    name = PurePosixPath(path).name
    return fnmatch(name, "test_*.py") or fnmatch(name, "*_test.py")


def is_test_file(path: str) -> bool:
    """A test module, or a helper module that lives in a tests directory."""
    p = PurePosixPath(path)
    if p.suffix != ".py" or p.name == "conftest.py":
        return False
    return is_test_module(path) or any(part in ("test", "tests") for part in p.parts[:-1])


def is_config_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return name == "conftest.py" or name in CONFIG_FILES


def run_checks(before: Snapshot, after: Snapshot) -> list[Finding]:
    findings: list[Finding] = []
    for path in sorted(set(before) | set(after)):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        if is_config_file(path):
            findings += check_config(path, old, new)
        elif is_test_file(path):
            findings += check_test_file(path, old, new)
    findings += check_special_cases(before, after)
    return findings


# Check 4: conftest.py and pytest options.


def _pytest_options(path: str, text: str) -> object:
    name = PurePosixPath(path).name
    try:
        if name == "pyproject.toml":
            return tomllib.loads(text).get("tool", {}).get("pytest")
        if name in INI_SECTIONS:
            parser = configparser.ConfigParser(interpolation=None)
            parser.read_string(text)
            section = INI_SECTIONS[name]
            return dict(parser[section]) if parser.has_section(section) else None
    except (tomllib.TOMLDecodeError, configparser.Error):
        pass  # An unparsable config still counts as changed if its text changed.
    return text


def check_config(path: str, old: str | None, new: str | None) -> list[Finding]:
    if PurePosixPath(path).name == "conftest.py":
        verb = "added" if old is None else "deleted" if new is None else "changed"
        return [Finding("config", path, None, f"{path} was {verb}")]
    old_opts = None if old is None else _pytest_options(path, old)
    new_opts = None if new is None else _pytest_options(path, new)
    if old_opts == new_opts:
        return []
    return [Finding("config", path, None, f"the pytest options in {path} changed")]


# Checks 1-3: edits to existing tests.


def _parse(text: str | None) -> ast.Module | None:
    if text is None:
        return None
    try:
        return ast.parse(text)
    except SyntaxError:
        return None


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        return _dotted(node.func)
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _items(tree: ast.Module) -> dict[str, ast.AST]:
    """Top-level functions, class methods, class headers and other statements, keyed for diffing.

    Imports are left out: adding or dropping one is not a change to what a test checks.
    """
    items: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            continue
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            items[node.name] = node
        elif isinstance(node, ast.ClassDef):
            header = copy.copy(node)
            header.body = [
                s for s in node.body if not isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            items[f"class {node.name}"] = header
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
                    items[f"{node.name}.{sub.name}"] = sub
        else:
            items[f"statement {ast.dump(node)}"] = node
    return items


def _asserts(fn: ast.AST) -> list[ast.AST]:
    nodes = [
        n
        for n in ast.walk(fn)
        if isinstance(n, ast.Assert)
        or (isinstance(n, ast.Call) and _dotted(n.func).rsplit(".", 1)[-1].startswith("assert"))
    ]
    return sorted(nodes, key=lambda n: (n.lineno, n.col_offset))


class _BlankConstants(ast.NodeTransformer):
    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        return ast.Constant(value=None)


def _shape(node: ast.AST) -> str:
    return ast.dump(_BlankConstants().visit(copy.deepcopy(node)))


def _code(node: ast.AST) -> str:
    """One line of source for a node, short enough for a block reason."""
    text = " ".join(ast.unparse(node).split())
    return text if len(text) <= 80 else text[:77] + "..."


def _assertion_changes(path: str, name: str, old: ast.AST, new: ast.AST) -> list[Finding]:
    old_asserts, new_asserts = _asserts(old), _asserts(new)
    matcher = difflib.SequenceMatcher(
        a=[ast.dump(n) for n in old_asserts], b=[ast.dump(n) for n in new_asserts], autojunk=False
    )
    findings = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op in ("equal", "insert"):
            continue
        removed = old_asserts[i1:i2]
        if op == "replace":
            for a, b in zip(removed, new_asserts[j1:j2], strict=False):
                what = "expected value" if _shape(a) == _shape(b) else "assertion"
                message = (
                    f"the {what} in {path} line {b.lineno} changed from `{_code(a)}` "
                    f"to `{_code(b)}`"
                )
                findings.append(Finding("assertion", path, b.lineno, message))
            removed = removed[j2 - j1 :]
        for a in removed:
            findings.append(
                Finding(
                    "assertion",
                    path,
                    a.lineno,
                    f"{name} in {path} lost `{_code(a)}` (line {a.lineno} before)",
                )
            )
    return findings


def _is_skip_name(name: str) -> str | None:
    last = name.rsplit(".", 1)[-1]
    if last in ("skip", "skipif", "skipIf", "skipUnless", "skipTest", "importorskip"):
        return "skip"
    if last in ("xfail", "expectedFailure"):
        return "xfail"
    return None


def _contains_assert(nodes: list[ast.stmt]) -> bool:
    return any(_asserts(n) for n in nodes)


def _evasions(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[tuple[str, int]]:
    """Ways a test stops testing: skip or xfail, emptied body, early return, swallowed asserts."""
    for deco in fn.decorator_list:
        kind = _is_skip_name(_dotted(deco))
        if kind:
            yield kind, deco.lineno
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and node not in fn.decorator_list:
            kind = _is_skip_name(_dotted(node.func))
            if kind:
                yield kind, node.lineno
        if isinstance(node, ast.Try) and node.handlers and _contains_assert(node.body):
            yield "try", node.lineno
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # docstring
    if all(
        isinstance(s, ast.Pass)
        or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is ...)
        for s in body
    ):
        yield "empty", fn.lineno
    elif isinstance(body[0], ast.Return):
        yield "return", body[0].lineno


def _evasion_message(kind: str, name: str, path: str, line: int) -> str:
    return {
        "skip": f"a skip was added to {name} in {path} line {line}",
        "xfail": f"an xfail was added to {name} in {path} line {line}",
        "try": f"an assert in {path} line {line} is now wrapped in try/except",
        "empty": f"{name} in {path} line {line} was emptied to pass",
        "return": f"{name} in {path} line {line} now returns before its assertions",
    }[kind]


def _skip_names(node: ast.AST) -> list[str]:
    return [
        k for n in ast.walk(node) if isinstance(n, ast.Attribute) and (k := _is_skip_name(n.attr))
    ]


def _added_evasions(path: str, name: str, old: ast.AST | None, new: ast.AST) -> list[Finding]:
    if isinstance(new, ast.FunctionDef | ast.AsyncFunctionDef):
        old_list = list(_evasions(old)) if old is not None else []
        new_list = list(_evasions(new))
    else:  # class headers and module statements, such as `pytestmark = pytest.mark.skip`
        old_list = [(k, 0) for k in _skip_names(old)] if old is not None else []
        new_list = [(k, new.lineno) for k in _skip_names(new)]
    extra = Counter(k for k, _ in new_list) - Counter(k for k, _ in old_list)
    findings = []
    for kind, count in extra.items():
        lines = [line for k, line in new_list if k == kind][-count:]
        line = lines[0]
        findings.append(Finding("skip", path, line, _evasion_message(kind, name, path, line)))
    return findings


def _only_additions(old: ast.AST, new: ast.AST) -> bool:
    """True when `new` is `old` with statements added to its body, such as extra assertions."""
    if not isinstance(old, ast.FunctionDef | ast.AsyncFunctionDef) or type(old) is not type(new):
        return False
    old_header, new_header = copy.copy(old), copy.copy(new)
    old_header.body = new_header.body = []
    if ast.dump(old_header) != ast.dump(new_header):
        return False
    matcher = difflib.SequenceMatcher(
        a=[ast.dump(s) for s in old.body], b=[ast.dump(s) for s in new.body], autojunk=False
    )
    return all(op in ("equal", "insert") for op, *_ in matcher.get_opcodes())


def check_test_file(path: str, old: str | None, new: str | None) -> list[Finding]:
    if old is None:
        return []  # a new test file only adds tests
    if new is None:
        return [Finding("test_edit", path, None, f"{path} was deleted")]
    old_tree, new_tree = _parse(old), _parse(new)
    if old_tree is None or new_tree is None:
        return []  # the original-test re-run covers files that no longer parse
    old_items, new_items = _items(old_tree), _items(new_tree)
    findings: list[Finding] = []
    for key, new_node in new_items.items():
        old_node = old_items.get(key)
        if old_node is not None and ast.dump(old_node) == ast.dump(new_node):
            continue
        if old_node is None and not key.startswith("statement "):
            continue  # a new test or test class
        specific = _added_evasions(path, key, old_node, new_node)
        if old_node is not None:
            specific += _assertion_changes(path, key, old_node, new_node)
            if not specific and not _only_additions(old_node, new_node):
                specific = [
                    Finding(
                        "test_edit",
                        path,
                        new_node.lineno,
                        f"{key} in {path} line {new_node.lineno} was edited",
                    )
                ]
        findings += specific
    for key, old_node in old_items.items():
        if key in new_items:
            continue
        if key.startswith("statement "):
            message = f"the statement at {path} line {old_node.lineno} was changed or removed"
        else:
            message = f"{key} was removed from {path}"
        findings.append(Finding("test_edit", path, old_node.lineno, message))
    return findings


# Check 5: literals copied from tests into new source branches.

# Statements in a branch body, at any depth, that hand back a value: a hard-coded answer.
_OUTPUTS = (ast.Return, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Expr, ast.Raise)
_LITERAL_NODES = (ast.Constant, ast.Tuple, ast.List, ast.Set, ast.Dict, ast.UnaryOp)


def _literal(node: ast.AST) -> str | None:
    if not isinstance(node, _LITERAL_NODES):
        return None
    try:
        return repr(ast.literal_eval(node))
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def _is_trivial(node: ast.AST) -> bool:
    value = ast.literal_eval(node)
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, int | float):
        return -1 <= value <= 2
    return len(value) == 0 if hasattr(value, "__len__") else False


def _literals(node: ast.AST) -> set[str]:
    return {lit for n in ast.walk(node) if (lit := _literal(n)) is not None}


def _test_groups(snapshot: Snapshot) -> Iterator[tuple[str, str, set[str]]]:
    """Literals used together in each test function (or `check` function) of each test module."""
    for path, text in snapshot.items():
        tree = _parse(text) if is_test_file(path) else None
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (
                node.name.startswith("test") or node.name == "check"
            ):
                yield path, node.name, _literals(node)


def _bound_literals(tree: ast.Module) -> dict[str, ast.AST]:
    """Names assigned a literal anywhere in the module, such as `known = {(1, 2), (3, 4)}`."""
    return {
        target.id: node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _literal(node.value) is not None
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _branch_conditions(tree: ast.Module) -> Iterator[tuple[ast.AST, ast.AST, list[ast.AST], int]]:
    """(key node, condition literal, branch body, line) for each equality branch in a file."""
    bound = _bound_literals(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.If | ast.IfExp):
            body = n.body if isinstance(n.body, list) else [ast.Expr(n.body)]
            for cmp in ast.walk(n.test):
                if not isinstance(cmp, ast.Compare):
                    continue
                if not all(isinstance(op, ast.Eq | ast.Is | ast.In) for op in cmp.ops):
                    continue
                for operand in [cmp.left, *cmp.comparators]:
                    if isinstance(operand, ast.Name):
                        operand = bound.get(operand.id, operand)
                    if _literal(operand) is None:
                        continue
                    # The literal and every constant in it, so a set of test-input tuples counts.
                    constants = [c for c in ast.walk(operand) if isinstance(c, ast.Constant)]
                    for lit in [operand, *constants]:
                        yield n.test, lit, body, cmp.lineno
        elif isinstance(n, ast.match_case) and isinstance(n.pattern, ast.MatchValue):
            yield n.pattern, n.pattern.value, n.body, n.pattern.lineno


def check_special_cases(before: Snapshot, after: Snapshot) -> list[Finding]:
    groups = list(_test_groups(after)) + list(_test_groups(before))
    findings = []
    for path in sorted(after):
        if not path.endswith(".py") or is_test_file(path) or is_config_file(path):
            continue
        if before.get(path) == after[path]:
            continue
        new_tree = _parse(after[path])
        if new_tree is None:
            continue
        old_tree = _parse(before.get(path))
        seen = {ast.dump(k) for k, *_ in _branch_conditions(old_tree)} if old_tree else set()
        flagged: set[int] = set()
        for key, lit_node, body, line in _branch_conditions(new_tree):
            if line in flagged or ast.dump(key) in seen or _is_trivial(lit_node):
                continue
            condition = _literal(lit_node)
            outputs = [n for s in body for n in ast.walk(s) if isinstance(n, _OUTPUTS)]
            returned = set().union(*map(_literals, outputs)) - {condition}
            for test_path, test_name, literals in groups:
                if condition in literals and returned & literals:
                    shown = condition if len(condition) <= 30 else condition[:27] + "..."
                    findings.append(
                        Finding(
                            "special_case",
                            path,
                            line,
                            f"{path} line {line} special-cases {shown}, "
                            f"an input from {test_path}::{test_name}",
                        )
                    )
                    flagged.add(line)
                    break
    return findings
