import asyncio

import pytest

from dfs_webworker import invoke
from dfs_webworker.store import Store
from dfs_webworker.types import FakeJsProxy


def test_delete_ignores_missing_keys():
    Store.delete("missing")


def test_pop_returns_none_for_missing_keys():
    assert Store.pop("missing") is None


def test_pop_removes_saved_value():
    model_id = Store.save({"model": True})
    assert Store.pop(model_id) == {"model": True}
    assert model_id not in Store._store


@pytest.mark.parametrize("route", ["/pyfunc/init", "/pyfunc/compute", "/pyfunc/deinit"])
def test_worker_rejects_saved_python_model_routes(route: str) -> None:
    result = asyncio.run(invoke(route, FakeJsProxy({})))
    assert result["status"] == "error"
    assert result["error_message"] == f"Route {route} not found"
