import math

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from luml.settings import Settings, config


def create_database_engine(settings: Settings) -> AsyncEngine:
    statement_timeout = math.ceil(settings.POSTGRESQL_STATEMENT_TIMEOUT_SECONDS * 1000)
    return create_async_engine(
        settings.POSTGRESQL_DSN,
        pool_size=settings.POSTGRESQL_POOL_SIZE,
        max_overflow=settings.POSTGRESQL_MAX_OVERFLOW,
        pool_timeout=settings.POSTGRESQL_POOL_TIMEOUT_SECONDS,
        connect_args={"server_settings": {"statement_timeout": str(statement_timeout)}},
    )


engine = create_database_engine(config)
