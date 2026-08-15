import json
import uuid
from datetime import datetime, timezone

from app.api.schemas import ObservationCreate
from app.core.config import get_settings
from app.db.redis import redis
from app.services.fingerprint import canonical_json, signal_fingerprint

settings = get_settings()


async def enqueue_observation(observation: ObservationCreate, *, observation_id: uuid.UUID | None = None) -> tuple[uuid.UUID, str]:
    observation_id = observation_id or uuid.uuid4()
    fingerprint = signal_fingerprint(
        event_type=observation.event_type,
        company_domain=observation.company.domain,
        payload=observation.payload,
    )

    stream_id = await redis.xadd(
        settings.stream_name,
        {
            "observation_id": str(observation_id),
            "source": observation.source,
            "event_type": observation.event_type,
            "company_name": observation.company.name,
            "company_domain": observation.company.domain or "",
            "company_identifiers": canonical_json(observation.company.identifiers),
            "observed_at": observation.observed_at.astimezone(timezone.utc).isoformat(),
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "payload": canonical_json(observation.payload),
            "fingerprint": fingerprint,
        },
        maxlen=1_000_000,
        approximate=True,
    )
    return observation_id, stream_id
