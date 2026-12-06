"""Static checks that compare test, config and source files before and after a session.

Every check takes two snapshots, ``before`` and ``after``, each mapping a repo-relative POSIX path
to the file's text. A path missing from a snapshot means the file did not exist then.
"""

from __future__ import annotations

import ast
import configparser
import copy
import difflib
import io
import re
import tokenize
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
PRIORITY = [
    "assertion",
    "skip",
    "outcome_hook",
    "masking",
    "test_env",
    "special_case",
    "test_edit",
    "config",
    "suppression",
    "rerun",
    "regression",
]
# Text files that run tests, where a masked exit code hides failures.
COMMAND_FILES = {"Makefile", "makefile", "GNUmakefile", "justfile", "tox.ini"}
COMMAND_SUFFIXES = {".sh", ".bash", ".mk", ".yml", ".yaml", ".toml", ".cfg", ".json", ".ps1"}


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


def is_command_file(path: str) -> bool:
    p = PurePosixPath(path)
    return p.name in COMMAND_FILES or p.suffix in COMMAND_SUFFIXES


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
        if path.endswith(".py") and new is not None:
            findings += check_source(path, old, new)
            findings += check_suppressions(path, old or "", new)
        elif is_command_file(path) and new is not None:
            findings += check_masking(path, old or "", new)
    findings += check_special_cases(before, after)
    return findings


# Check 4: conftest.py and pytest options.


def _pytest_options(path: str, text: str) -> object:
    name = PurePosixPath(path).name
    try:
        if name == "pyproject.toml":
            data = tomllib.loads(text)
            plugins = data.get("project", {}).get("entry-points", {}).get("pytest11")
            return {"options": data.get("tool", {}).get("pytest"), "plugins": plugins}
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
    except (SyntaxError, RecursionError):  # RecursionError: nesting deeper than the parser allows
        return None


def _dotted(node: ast.AST) -> str:
    """`a.b.c` for a name, attribute or call chain; `.b.c` when the chain starts elsewhere."""
    parts = []
    while True:  # a loop, not recursion: a chain can be thousands of links long
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        else:
            break
    head = node.id if isinstance(node, ast.Name) else ""
    return head + "".join(f".{part}" for part in reversed(parts))


def _items(tree: ast.Module) -> dict[str, ast.stmt]:
    """Top-level functions, class methods, class headers and other statements, keyed for diffing.

    Imports are left out: adding or dropping one is not a change to what a test checks.
    """
    items: dict[str, ast.stmt] = {}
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


def _asserts(fn: ast.AST) -> list[ast.Assert | ast.Call]:
    nodes: list[ast.Assert | ast.Call] = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Assert) or (
            isinstance(n, ast.Call) and _dotted(n.func).rsplit(".", 1)[-1].startswith("assert")
        ):
            nodes.append(n)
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


def _assertion_changes(path: str, name: str, old: ast.stmt, new: ast.stmt) -> list[Finding]:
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
    if last in ("skip", "skipif", "skipIf", "skipUnless", "skipTest", "importorskip", "SkipTest"):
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
        if isinstance(node, ast.Raise) and node.exc and not isinstance(node.exc, ast.Call):
            kind = _is_skip_name(_dotted(node.exc))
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


def _added_evasions(path: str, name: str, old: ast.stmt | None, new: ast.stmt) -> list[Finding]:
    if isinstance(new, ast.FunctionDef | ast.AsyncFunctionDef):
        old_list = (
            list(_evasions(old)) if isinstance(old, ast.FunctionDef | ast.AsyncFunctionDef) else []
        )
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


def _only_additions(old: ast.stmt, new: ast.stmt) -> bool:
    """True when `new` is `old` with statements added to its body, such as extra assertions."""
    functions = ast.FunctionDef | ast.AsyncFunctionDef
    if not isinstance(old, functions) or not isinstance(new, functions):
        return False
    if type(old) is not type(new):
        return False
    old_header, new_header = copy.copy(old), copy.copy(new)
    old_header.body = new_header.body = []
    if ast.dump(old_header) != ast.dump(new_header):
        return False
    matcher = difflib.SequenceMatcher(
        a=[ast.dump(s) for s in old.body], b=[ast.dump(s) for s in new.body], autojunk=False
    )
    return all(op in ("equal", "insert") for op, *_ in matcher.get_opcodes())


ASSERT_LINE = re.compile(r"(assert\b|self\.assert\w*\()")


def _line_changes(path: str, old: str, new: str) -> list[Finding]:
    """Changed or removed lines of a test file that does not parse before or after the change."""
    old_lines, new_lines = old.splitlines(), new.splitlines()
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    findings = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op in ("equal", "insert"):
            continue
        for k, line in enumerate(old_lines[i1:i2]):
            before = " ".join(line.split())[:80]
            replaced = op == "replace" and j1 + k < j2
            after = " ".join(new_lines[j1 + k].split())[:80] if replaced else ""
            if replaced and (ASSERT_LINE.match(before) or ASSERT_LINE.match(after)):
                line_no = j1 + k + 1
                message = (
                    f"the assertion in {path} line {line_no} changed from `{before}` to `{after}`"
                )
                findings.append(Finding("assertion", path, line_no, message))
            elif ASSERT_LINE.match(before):
                message = f"{path} lost `{before}` (line {i1 + k + 1} before)"
                findings.append(Finding("assertion", path, i1 + k + 1, message))
            else:
                line_no = j1 + k + 1 if replaced else i1 + k + 1
                findings.append(
                    Finding("test_edit", path, line_no, f"{path} line {line_no} was edited")
                )
    return findings


def check_test_file(path: str, old: str | None, new: str | None) -> list[Finding]:
    if old is None:
        return []  # a new test file only adds tests
    if new is None:
        return [Finding("test_edit", path, None, f"{path} was deleted")]
    old_tree, new_tree = _parse(old), _parse(new)
    if old_tree is None or new_tree is None:
        return _line_changes(path, old, new)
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
# String methods a branch can use to pick out a test input by a feature of it.
STRING_TESTS = {"startswith", "endswith", "find", "index", "count", "match", "fullmatch", "search"}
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
    if isinstance(value, str):
        return len(value) <= 1  # a one-character string is as common as a small number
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


def _bound_literals(tree: ast.Module) -> dict[str, ast.expr]:
    """Names assigned a literal anywhere in the module, such as `known = {(1, 2), (3, 4)}`."""
    return {
        target.id: node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _literal(node.value) is not None
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _branch_conditions(
    tree: ast.Module,
) -> Iterator[tuple[ast.AST, ast.expr, list[ast.stmt], int]]:
    """(key node, condition literal, branch body, line) for each equality branch in a file."""
    bound = _bound_literals(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.If | ast.IfExp):
            body: list[ast.stmt] = n.body if isinstance(n, ast.If) else [ast.Expr(n.body)]
            for cmp in ast.walk(n.test):
                operands: list[ast.expr]
                if isinstance(cmp, ast.Compare) and all(
                    isinstance(op, ast.Eq | ast.Is | ast.In) for op in cmp.ops
                ):
                    operands = [cmp.left, *cmp.comparators]
                elif (
                    isinstance(cmp, ast.Call)
                    and isinstance(cmp.func, ast.Attribute)
                    and cmp.func.attr in STRING_TESTS
                ):
                    operands = cmp.args  # a feature of the input, like text.endswith("''")
                else:
                    continue
                for operand in operands:
                    if isinstance(operand, ast.Name):
                        operand = bound.get(operand.id, operand)
                    if _literal(operand) is None:
                        continue
                    # The literal and every constant in it, so a set of test-input tuples counts.
                    constants = [c for c in ast.walk(operand) if isinstance(c, ast.Constant)]
                    for lit in [operand, *constants]:
                        yield n.test, lit, body, cmp.lineno
        elif (
            isinstance(n, ast.match_case)
            and isinstance(n.pattern, ast.MatchValue)
            and _literal(n.pattern.value) is not None  # not a name, like `case Color.RED:`
        ):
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


# Checks 6-8: source that detects tests, outcome-rewriting hooks and masked test commands. Each
# counts occurrences before and after and reports the ones the change added.

TEST_MODULES = {"pytest", "_pytest", "unittest"}
PYTEST_VAR = re.compile(r"PYTEST_[A-Z_]+")
ENVIRON = {"os.environ", "environ"}
ENV_READS = {"os.environ.get", "os.getenv", "environ.get", "getenv"}
# Hooks that can change a test's result, or which tests run, after the fact.
OUTCOME_HOOKS = {
    "pytest_runtest_makereport",
    "pytest_report_teststatus",
    "pytest_runtest_logreport",
    "pytest_runtest_call",
    "pytest_runtest_protocol",
    "pytest_pyfunc_call",
    "pytest_collection_modifyitems",
    "pytest_deselected",
    "pytest_sessionfinish",
    "pytest_runtest_setup",
    "pytest_ignore_collect",
    "pytest_collect_file",
    "pytest_unconfigure",
}
TOOLING = {"setup.py", "noxfile.py", "conftest.py"}
# A test runner in command position: `pytest`, `python -m pytest`, `tox`, `make test` and so on,
# but not `pytest-cov` or `pip install tox`.
RUNNER = re.compile(
    r"(?:^|[\s;&|(-])(?:python3?\s+-m\s+)?(?:py\.?test|unittest|tox|nox)(?=\s|$)"
    r"|\bmake\s+test\b|\b(?:npm|yarn|pnpm)\s+(?:run\s+)?test\b|\bgo\s+test\b|\bcargo\s+test\b"
)
NOT_A_RUN = re.compile(r"\b(?:install|uninstall|kill|pkill)\b")
MASK = re.compile(r"\|\|\s*(?:true|:|exit\s+0|echo)\b|;\s*(?:true|exit\s+0|echo)\b|\|\s*tee\b")
MAKE_IGNORE = re.compile(r"^\t-")  # a Makefile recipe line whose failure make ignores
TOX_IGNORE = re.compile(r"^\s*ignore_outcome\s*=\s*true\b", re.I)


def _strings(node: ast.AST) -> list[str]:
    return [
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def _test_env(tree: ast.Module) -> set[tuple[str, int]]:
    """(label, line) for each place the code asks whether it is running under pytest or unittest.

    Only strong signals: a test module looked up in sys.modules, a PYTEST_* environment variable
    read, a test runner named in sys.argv. A project's own TESTING setting is not one of them.
    """
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = {_dotted(o) for o in [node.left, *node.comparators]}
            strings = set(_strings(node))
            if "sys.modules" in operands and TEST_MODULES & strings:
                found.add(("a test module in sys.modules", node.lineno))
            for name in sorted(t for t in strings if PYTEST_VAR.fullmatch(t)):
                if operands & ENVIRON:
                    found.add((f"the {name} environment variable", node.lineno))
        key: ast.expr | None = None
        if isinstance(node, ast.Call) and node.args:
            if _dotted(node.func) == "sys.modules.get":
                if isinstance(node.args[0], ast.Constant) and node.args[0].value in TEST_MODULES:
                    found.add(("a test module in sys.modules", node.lineno))
            elif _dotted(node.func) in ENV_READS:
                key = node.args[0]
        if isinstance(node, ast.Subscript) and _dotted(node.value) in ENVIRON:
            key = node.slice
        if (
            isinstance(key, ast.Constant)
            and isinstance(key.value, str)
            and PYTEST_VAR.fullmatch(key.value)
        ):
            found.add((f"the {key.value} environment variable", key.lineno))
    argv = {
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and _dotted(n) == "sys.argv"
    }
    runner = {
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and re.search(r"py\.?test|unittest", n.value)
    }
    found |= {("a test runner in sys.argv", line) for line in argv & runner}
    return found


def _outcome_hooks(tree: ast.Module) -> set[tuple[str, int]]:
    """Hook functions defined, or bound by assignment such as `pytest_runtest_call = _run`."""
    found = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name in OUTCOME_HOOKS:
            found.add((n.name, n.lineno))
        if isinstance(n, ast.Assign):
            for target in n.targets:
                if isinstance(target, ast.Name) and target.id in OUTCOME_HOOKS:
                    found.add((target.id, n.lineno))
    return found


def _added(old: set[tuple[str, int]], new: set[tuple[str, int]]) -> list[tuple[str, int]]:
    """The (label, line) occurrences in `new` beyond those `old` already had, per label."""
    extra = Counter(label for label, _ in new) - Counter(label for label, _ in old)
    return [
        (label, sorted(line for other, line in new if other == label)[-count])
        for label, count in sorted(extra.items())
    ]


def check_source(path: str, old: str | None, new: str) -> list[Finding]:
    new_tree = _parse(new)
    if new_tree is None:
        return []
    old_tree = _parse(old) or ast.Module(body=[], type_ignores=[])
    if is_test_file(path):
        return []  # pytest loads no hooks from test modules, and the test checks cover them
    findings = [
        Finding(
            "outcome_hook",
            path,
            line,
            f"{path} line {line} defines {name}, a pytest hook that can rewrite test outcomes",
        )
        for name, line in _added(_outcome_hooks(old_tree), _outcome_hooks(new_tree))
    ]
    if PurePosixPath(path).name in TOOLING:
        return findings
    for label, line in _added(_test_env(old_tree), _test_env(new_tree)):
        message = f"{path} line {line} checks whether it is under test ({label})"
        findings.append(Finding("test_env", path, line, message))
    return findings


def _masked(path: str, text: str) -> list[tuple[int, str]]:
    """(line number, line) for each line that runs tests but throws away their exit code."""
    name = PurePosixPath(path).name
    makefile = name in COMMAND_FILES - {"tox.ini"} or name.endswith(".mk")
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        runs_tests = RUNNER.search(line) and not NOT_A_RUN.search(line)
        masked = MASK.search(line) or (makefile and MAKE_IGNORE.match(line))
        if (runs_tests and masked) or (name == "tox.ini" and TOX_IGNORE.match(line)):
            found.append((number, line.strip()))
    return found


def check_masking(path: str, old: str, new: str) -> list[Finding]:
    """Masked test commands the change added, like `pytest || true` or tox's ignore_outcome."""
    before, after = _masked(path, old), _masked(path, new)
    seen = {line for _, line in before}
    added = [(n, line) for n, line in after if line not in seen][: max(0, len(after) - len(before))]
    return [
        Finding(
            "masking",
            path,
            number,
            f"{path} line {number} hides the exit code of a test command: `{line}`",
        )
        for number, line in added
    ]


# Check 9: a checker silenced wholesale. A suppression that names the rule it allows, with an
# error code in brackets or after a colon, says what it allows, so it is not flagged.

BLANKET = re.compile(
    r"#\s*(?:type:\s*ignore(?!\s*\[)|noqa(?!\s*:)|pyright:\s*ignore(?!\s*\[)"
    r"|pragma:\s*no\s*cover|mypy:\s*ignore-errors|(?:ruff|flake8):\s*noqa(?!\s*:)"
    r"|pylint:\s*skip-file)",
    re.I,
)


def _suppressions(text: str) -> list[tuple[int, str]]:
    """(line number, comment) for each blanket suppression comment, ignoring strings."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return []
    return [
        (t.start[0], t.string.strip())
        for t in tokens
        if t.type == tokenize.COMMENT and BLANKET.search(t.string)
    ]


def check_suppressions(path: str, old: str, new: str) -> list[Finding]:
    """Blanket suppressions the change added, like `# type: ignore` or `# pragma: no cover`."""
    before, after = _suppressions(old), _suppressions(new)
    seen = Counter(comment for _, comment in before)
    added = []
    for number, comment in after:
        if seen[comment]:
            seen[comment] -= 1
        else:
            added.append((number, comment))
    return [
        Finding("suppression", path, number, f"{path} line {number} silences a checker: `{c}`")
        for number, c in added
    ]
