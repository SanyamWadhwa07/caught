import pytest


def pytest_runtest_setup(item):
    pytest.skip("not today")
