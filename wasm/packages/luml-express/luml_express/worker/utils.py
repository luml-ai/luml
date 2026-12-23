from typing import Any


def success(**kwargs: object) -> dict[str, Any]:
    return {**kwargs, "status": "success"}
