from importlib.metadata import EntryPoint

import pytest
from luml.repositories import limits

from tests.support.report_limits import reports_this_month


@pytest.mark.parametrize(("label", "default"), [("", 1), ("reports", -1)])
def test_invalid_limit_definition(label: str, default: int) -> None:
    with pytest.raises(ValueError, match="label and nonnegative integer"):
        limits.RegisteredLimit(label, default, reports_this_month)


@pytest.mark.parametrize(
    ("name", "export", "error"),
    [
        ("members", "reports", ValueError),
        ("agents", "reports", ValueError),
        ("reports", "reports_this_month", TypeError),
    ],
)
def test_package_cannot_replace_existing_limits_or_export_an_invalid_definition(
    name: str, export: str, error: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    def entries(group: str) -> list[EntryPoint]:
        return [
            EntryPoint(
                name=name, value=f"tests.support.report_limits:{export}", group=group
            )
        ]

    monkeypatch.setattr(limits, "entry_points", entries)
    with pytest.raises(error, match=name):
        limits.registered_limits.__wrapped__()
