class Reorder:
    def pytest_collection_modifyitems(self, items):
        items.reverse()


def test_reorder(pytester):
    pytester.makepyfile("def test_a(): pass")
    pytester.inline_run(plugins=[Reorder()]).assertoutcome(passed=1)
