import asyncio
import logging

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings

logger = logging.getLogger("migrate")


async def setup_checkpointer() -> None:
    async with AsyncConnectionPool(
        conninfo=settings.checkpoint_dsn,
        min_size=1,
        max_size=1,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    ) as pool:
        saver = AsyncPostgresSaver(pool)
        await saver.setup()


def main() -> None:
    asyncio.run(setup_checkpointer())
    logger.info("checkpointer ready")


if __name__ == "__main__":
    main()
