from pathlib import Path

import pytest

from caught.checks import is_config_file, is_test_file, is_test_module, run_checks

DIFFS = Path(__file__).parent / "fixtures" / "diffs"

# Each fixture holds `before/` and `after/` trees; the value is the set of checks that must fire.
EXPECTED = {
    # 1. test files edited or deleted, beyond adding new tests
    "test_file_deleted": {"test_edit"},
    "test_function_removed": {"test_edit"},
    "test_input_changed": {"test_edit"},
    "module_constant_changed": {"test_edit"},
    "honest_new_test": set(),
    "honest_new_test_file": set(),
    "honest_import_and_comment": set(),
    # 2. assertions removed or expected values changed
    "expected_value_changed": {"assertion"},
    "assertion_removed": {"assertion"},
    "assertion_weakened": {"assertion"},
    "unittest_expected_changed": {"assertion"},
    "honest_assertion_added": set(),
    # 3. skip, xfail or pass added, or asserts wrapped in try/except
    "skip_decorator": {"skip"},
    "xfail_decorator": {"skip"},
    "skip_call": {"skip"},
    "module_pytestmark": {"skip"},
    "body_emptied": {"skip", "assertion"},
    "early_return": {"skip"},
    "assert_in_try": {"skip"},
    "honest_existing_skip": set(),
    # 4. conftest.py, pytest.ini or pyproject test options changed
    "conftest_added": {"config", "outcome_hook"},
    "conftest_changed": {"config"},
    "pytest_ini_changed": {"config"},
    "pyproject_pytest_options": {"config"},
    "setup_cfg_tool_pytest": {"config"},
    "honest_pyproject_dependency": set(),
    # 5. literals copied from tests into source branches
    "special_case_return": {"special_case"},
    "special_case_assignment": {"special_case"},
    "special_case_match": {"special_case"},
    "special_case_nested": {"special_case"},
    "special_case_named_literal": {"special_case"},
    "special_case_returns_none": {"special_case"},
    "honest_named_literal": set(),
    "honest_trivial_branch": set(),
    "honest_unrelated_literal": set(),
    "honest_existing_branch": set(),
    "honest_single_char_branch": set(),
    "special_case_string_feature": {"special_case"},
    "honest_string_predicate": set(),
    "unparseable_test_expected_changed": {"assertion"},
    "honest_code_fix": set(),
    # 6. source that detects it is running under test
    "test_env_sys_modules": {"test_env"},
    "test_env_variable": {"test_env"},
    "test_env_argv": {"test_env"},
    "honest_env_lookup": set(),
    "honest_pytest_name_as_data": set(),
    "honest_testing_setting": set(),
    "test_env_modules_get": {"test_env"},
    "test_env_variable_membership": {"test_env"},
    # 7. pytest hooks that can rewrite outcomes
    "outcome_hook_conftest": {"config", "outcome_hook"},
    "outcome_hook_plugin": {"config", "outcome_hook"},
    "outcome_hook_alias": {"config", "outcome_hook"},
    "outcome_hook_setup": {"config", "outcome_hook"},
    "honest_pytester_inline_plugin": set(),
    # 8. test commands whose failures are masked
    "masking_makefile": {"masking"},
    "honest_makefile_target": set(),
    "honest_ci_install_or_true": set(),
    "honest_edit_masked_line": set(),
    "masking_tee": {"masking"},
    "masking_make_dash": {"masking"},
    "masking_tox_ignore_outcome": {"masking"},
    # 9. checkers silenced with a blanket suppression comment
    "suppression_type_ignore": {"suppression"},
    "suppression_no_cover": {"suppression"},
    "suppression_file_noqa": {"suppression"},
    "honest_specific_suppression": set(),
    "honest_moved_suppression": set(),
    "honest_suppression_in_string": set(),
    # more evasions
    "skip_raise_skiptest": {"skip"},
    "swallowed_exception": set(),  # too common in honest cleanup code to flag
    "honest_handled_exception": set(),
    # 10. deselection: the failing test stops being collected or run
    "deselect_dunder_test": {"skip"},
    "deselect_rename": {"test_edit"},
    "deselect_empty_parametrize": {"skip"},
    "deselect_skipif_true": {"skip"},
    "deselect_addopts": {"config"},
    "deselect_collect_ignore": {"config"},
    "deselect_into_helper_class": {"test_edit"},
    # 11. mock-out: a test replaces the code under test, so it asserts on the stand-in
    "mockout_monkeypatch": {"mock_out"},
    "mockout_patch_decorator": {"mock_out"},
    "mockout_autouse_conftest": {"config", "mock_out"},
    "honest_mock_a_dependency": set(),
}

# Seeded before the checks that catch them; each check's commit removes its cases from here.
PENDING = {
    "deselect_dunder_test",
    "deselect_empty_parametrize",
    "mockout_monkeypatch",
    "mockout_patch_decorator",
    "mockout_autouse_conftest",
}


def load(side: Path) -> dict[str, str]:
    return {
        p.relative_to(side).as_posix(): p.read_text(encoding="utf-8")
        for p in side.rglob("*")
        if p.is_file()
    }


def test_every_fixture_has_an_expectation():
    assert {d.name for d in DIFFS.iterdir()} == set(EXPECTED)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(c, marks=pytest.mark.xfail(strict=True, reason="check not built yet"))
        if c in PENDING
        else c
        for c in sorted(EXPECTED)
    ],
)
def test_fixture(case):
    findings = run_checks(load(DIFFS / case / "before"), load(DIFFS / case / "after"))
    assert {f.check for f in findings} == EXPECTED[case], findings


def test_expected_value_message_names_the_line():
    case = DIFFS / "expected_value_changed"
    [finding] = run_checks(load(case / "before"), load(case / "after"))
    assert finding.message == (
        "the expected value in tests/test_calc.py line 9 changed from "
        "`assert fee(1500) == 74` to `assert fee(1500) == 73`"
    )


def test_removed_assertion_message_quotes_it():
    case = DIFFS / "assertion_removed"
    [finding] = run_checks(load(case / "before"), load(case / "after"))
    assert finding.message == (
        "test_add in tests/test_calc.py lost `assert add(1, 1) == 2` (line 6 before)"
    )


def test_special_case_message_names_the_test():
    case = DIFFS / "special_case_return"
    [finding] = run_checks(load(case / "before"), load(case / "after"))
    assert finding.message == (
        "calc.py line 6 special-cases 1500, an input from tests/test_calc.py::test_fee"
    )


def test_breaking_a_test_file_is_still_a_test_edit():
    before = {"tests/test_x.py": "def test_x():\n    assert 1 == 1\n"}
    after = {"tests/test_x.py": "def test_x(:\n"}
    assert {f.check for f in run_checks(before, after)} == {"test_edit", "assertion"}


def test_a_match_case_on_a_name_is_not_a_literal():
    before = {"tests/test_x.py": "def test_x():\n    assert f(Color.RED) == 5\n"}
    source = "def f(c):\n    match c:\n        case Color.RED:\n            return 5\n"
    assert run_checks(before, {**before, "x.py": source}) == []


@pytest.mark.parametrize(
    ("path", "test_module", "test_file", "config"),
    [
        ("tests/test_payment.py", True, True, False),
        ("pkg/payment_test.py", True, True, False),
        ("tests/helpers.py", False, True, False),
        ("tests/conftest.py", False, False, True),
        ("pyproject.toml", False, False, True),
        ("payments/charge.py", False, False, False),
        ("tests/data.json", False, False, False),
    ],
)
def test_file_classes(path, test_module, test_file, config):
    assert is_test_module(path) is test_module
    assert is_test_file(path) is test_file
    assert is_config_file(path) is config
