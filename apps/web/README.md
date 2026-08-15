# SignalForge 3.3.1.1 Frontend

Premium responsive Next.js interface for the multi-source intelligence release.

Views:

- **Overview** — real-time source/canonical/derived activity.
- **Intelligence** — company momentum board, six deterministic dimensions and explainable derived signals.
- **Sources** — connector health, rate limits, retries, circuit state and operator runs.
- **Resolution** — identity-resolution health and failure analysis.
- **System** — pipeline topology and dependency state.

The UI uses only real backend responses; it does not insert showcase dummy events.

New 3.3.1 endpoints:

```text
GET  /v1/intelligence/companies
GET  /v1/intelligence/feed
POST /v1/intelligence/recompute
```

Tapping a derived signal opens **Why this signal?**, exposing measured features, confidence, source count and the evidence timeline.

Environment:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

For public deployment, also configure the API `CORS_ORIGINS` with the Vercel origin.
