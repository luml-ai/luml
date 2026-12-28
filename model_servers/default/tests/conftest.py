import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Give every test without a respx marker a router that fails on a route it never calls.

    The respx_mock fixture builds a fresh router, with assert_all_called=True, only for a
    test that carries the marker. Any other test gets the global router, which skips that
    check, so a test could pass with a route it never calls. A test that sets the marker
    itself keeps its own settings.
    """
    for item in items:
        if item.get_closest_marker("respx") is None:
            item.add_marker(pytest.mark.respx(assert_all_called=True))
