import logging
from importlib.metadata import EntryPoint

import pytest
from luml.repositories import limits

from tests.support.report_limits import reports_this_month


@pytest.mark.parametrize(("label", "default"), [("", 1), ("reports", -1)])
def test_invalid_limit_definition(label: str, default: int) -> None:
    with pytest.raises(ValueError, match="label and nonnegative integer"):
        limits.RegisteredLimit(label, default, reports_this_month)


def test_broken_package_limits_are_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def entries(group: str) -> list[EntryPoint]:
        exports = [
            ("members", "reports"),
            ("agents", "reports"),
            ("invalid", "reports_this_month"),
            ("missing", "missing_export"),
            ("reports", "reports"),
        ]
        return [
            EntryPoint(
                name=name, value=f"tests.support.report_limits:{export}", group=group
            )
            for name, export in exports
        ]

    monkeypatch.setattr(limits, "entry_points", entries)
    with caplog.at_level(logging.ERROR, logger=limits.__name__):
        definitions = limits.registered_limits.__wrapped__()
    assert list(definitions) == ["agents", "belts", "reports"]
    assert definitions["agents"].label == "agents limit per organization"
    skipped = [record.args for record in caplog.records]
    assert skipped == [("members",), ("agents",), ("invalid",), ("missing",)]
