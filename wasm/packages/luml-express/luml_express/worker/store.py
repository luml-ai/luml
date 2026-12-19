from uuid import uuid4


class Store:
    _store: dict[str, object] = {}

    @classmethod
    def save(cls, value: object) -> str:
        key = str(uuid4())
        cls._store[key] = value
        return key

    @classmethod
    def get(cls, key: str) -> object:
        return cls._store[key]

    @classmethod
    def pop(cls, key: str) -> object | None:
        return cls._store.pop(key, None)

    @classmethod
    def delete(cls, key: str) -> None:
        cls.pop(key)
