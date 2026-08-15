import hashlib
import json
from typing import Any


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def signal_fingerprint(
    *, event_type: str, company_domain: str | None, payload: dict[str, Any]
) -> str:
    material = "|".join(
        [
            event_type.strip().lower(),
            (company_domain or "").strip().lower(),
            canonical_json(payload),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
