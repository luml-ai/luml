from redis.asyncio import BlockingConnectionPool, Redis

from luml.settings import config


def create_redis_client(url: str) -> Redis:
    return Redis.from_pool(BlockingConnectionPool.from_url(url))


redis_client: Redis = create_redis_client(config.REDIS_URL)
