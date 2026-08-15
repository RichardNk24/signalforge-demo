# SignalForge Phase 3.3.1 — Intelligence Calibration

SignalForge 3.3.1 keeps the real multi-source architecture from 3.3 and calibrates the intelligence layer so the demo can defend **why a score should be trusted**.

## What this phase fixes

- GDELT story clustering + syndication detection
- irrelevant-news filtering before scoring
- explicit data coverage + signal maturity
- zero-baseline / missing-history handling
- hiring intensity separated from hiring momentum
- 6-hour ATS snapshot history even when the job set is unchanged
- Statuspage incident deduplication + impact/recency/duration risk model
- first website crawl becomes baseline, not a fake page change
- confidence based on independent evidence rather than raw row volume
- breadth/coverage-aware overall momentum calibration
- UI exposes Coverage, Maturity, Independent Evidence, and `Learning baseline`

See `docs/phase-3.3.1-calibration.md` for the scoring model.

## Best upgrade path: reuse your existing 3.3 data

There is **no schema change** in 3.3.1. You can reuse the current Phase 3.3 PostgreSQL/Redis/ClickHouse volumes and immediately recalibrate the observations you already collected.

From the old Phase 3.3 folder:

```powershell
docker compose down
```

Do **not** use `-v`.

Extract Phase 3.3.1, copy your existing `.env`, then start the new code with the old Compose project name:

```powershell
cd C:\Users\Guest-PC\Downloads\signalforge-phase3.3.1\signalforge-phase3.3.1
docker compose -p signalforge-phase33 up --build
```

This reuses volumes such as `signalforge-phase33_postgres_data` created by the Phase 3.3 folder name.

If your old project used another Compose project name, run `docker volume ls` and use the prefix shown there with `-p`.

## Recompute the existing corpus

```powershell
curl.exe -X POST "http://localhost:8000/v1/intelligence/recompute"
```

Then inspect:

```powershell
curl.exe "http://localhost:8000/v1/intelligence/companies?limit=20"
curl.exe "http://localhost:8000/v1/intelligence/feed?limit=50"
curl.exe http://localhost:8000/v1/pipeline-stats
```

Open:

```text
http://localhost:3000
```

The Intelligence view now shows calibration metadata directly.

## Important behavior after upgrade

Engineering may initially show:

```text
Learning baseline
```

rather than an absurd percentage increase. That is expected and desirable. The system now distinguishes **no historical coverage** from **observed zero activity**.

Hiring now exposes both:

```text
Hiring intensity
Hiring momentum
```

Momentum is not emitted until there is enough snapshot history. ATS snapshot identities now include a six-hour bucket, so unchanged job boards still build historical coverage over time.

## Tests

Backend calibration tests cover:

- zero-baseline engineering handling
- hiring intensity vs momentum
- syndicated-news clustering
- irrelevant-news filtering
- Statuspage incident-update collapse
- existing entity resolution / dedup / resilience tests

Run:

```powershell
docker compose exec api pytest -q
```

Expected build-time result for this package: **20 tests passed**.
