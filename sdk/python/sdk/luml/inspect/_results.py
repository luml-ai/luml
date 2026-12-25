import base64
import math
import re
import sys
from typing import Any, TypedDict

from pydantic_core import to_jsonable_python

DEFAULT_LIMIT = 20
type Row = dict[str, Any]


class Page(TypedDict):
    items: list[Row]
    omitted: int


def check_limit(limit: int) -> None:
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= sys.maxsize
    ):
        raise ValueError("limit must be a positive integer")


def bounded(value: object, limit: int) -> object:
    """Keep JSON payloads intact unless a nested array exceeds the requested limit."""
    if isinstance(value, dict):
        return {key: bounded(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        items = [bounded(item, limit) for item in value[:limit]]
        if len(value) > limit:
            return {"items": items, "omitted": len(value) - limit}
        return items
    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            return "NaN"
        return "Infinity" if value > 0 else "-Infinity"
    return to_jsonable_python(value, bytes_mode="base64")


def page(rows: list[Row], limit: int, total: int | None = None) -> Page:
    check_limit(limit)
    items = [
        {key: bounded(value, limit) for key, value in row.items()}
        for row in rows[:limit]
    ]
    return {
        "items": items,
        "omitted": (len(rows) if total is None else total) - len(items),
    }


def content(data: bytes) -> dict[str, str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None and not re.search(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text
    ):
        return {"encoding": "utf-8", "content": text}
    return {"encoding": "base64", "content": base64.b64encode(data).decode("ascii")}
