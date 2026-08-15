import asyncio
from datetime import datetime, timezone

import httpx

OBSERVATIONS = [
    {
        "source": "company_site",
        "event_type": "executive_hire",
        "company": {"name": "Acme AI", "domain": "acme.ai"},
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "payload": {"person": "Jane Smith", "role": "VP Sales", "previous_company": "Stripe"},
    },
    {
        "source": "news",
        "event_type": "headcount_growth",
        "company": {"name": "Vector Labs", "domain": "vectorlabs.dev"},
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "payload": {"previous": 41, "current": 58, "window_days": 90},
    },
]


async def main() -> None:
    async with httpx.AsyncClient(base_url="http://localhost:8000", timeout=5) as client:
        for observation in OBSERVATIONS:
            response = await client.post("/v1/observations", json=observation)
            response.raise_for_status()
            print(response.json())

        # Deliberately send one duplicate canonical observation.
        response = await client.post("/v1/observations", json=OBSERVATIONS[0])
        response.raise_for_status()
        print("duplicate:", response.json())


if __name__ == "__main__":
    asyncio.run(main())
