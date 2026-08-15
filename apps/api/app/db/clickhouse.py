import asyncio

import clickhouse_connect

from app.core.config import get_settings

settings = get_settings()


def _new_client():
    return clickhouse_connect.get_client(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        username=settings.clickhouse_user,
        password=settings.clickhouse_password,
        database=settings.clickhouse_db,
    )


async def ping_clickhouse() -> bool:
    def _ping() -> bool:
        client = None
        try:
            client = _new_client()
            return client.command("SELECT 1") == 1
        except Exception:
            return False
        finally:
            if client is not None:
                client.close()

    return await asyncio.to_thread(_ping)


async def insert_observation(row: list[object]) -> None:
    def _insert() -> None:
        client = _new_client()
        try:
            client.insert(
                "raw_observations",
                [row],
                column_names=[
                    "observation_id",
                    "source",
                    "event_type",
                    "company_id",
                    "company_name",
                    "company_domain",
                    "observed_at",
                    "ingested_at",
                    "payload",
                    "fingerprint",
                    "processing_ms",
                ],
            )
        finally:
            client.close()

    await asyncio.to_thread(_insert)
