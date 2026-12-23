import asyncio
from types import SimpleNamespace

import pytest

from luml_express.worker import invoke
from luml_express.worker.store import Store


def test_delete_ignores_missing_keys() -> None:
    Store.delete("missing")


def test_pop_returns_none_for_missing_keys() -> None:
    assert Store.pop("missing") is None


def test_pop_removes_saved_value() -> None:
    model_id = Store.save({"model": True})
    assert Store.pop(model_id) == {"model": True}
    assert model_id not in Store._store


@pytest.mark.parametrize("route", ["/pyfunc/init", "/pyfunc/compute", "/pyfunc/deinit"])
def test_worker_rejects_saved_python_model_routes(route: str) -> None:
    result = asyncio.run(invoke(route, SimpleNamespace(to_py=dict)))
    assert result is not None
    assert result["status"] == "error"
    assert result["error_message"] == f"Route {route} not found"
