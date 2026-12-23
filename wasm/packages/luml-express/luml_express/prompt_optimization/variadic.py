from typing import Any


class VariadicList(list[Any]):
    def __repr__(self) -> str:
        return f"VariadicList<{super().__repr__()}>"
