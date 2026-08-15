from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import get_settings
from app.sources.base import FetchResult, SourceObservation, SourcePolicy
from app.sources.http import SourceHttpClient
from app.sources.watchlist import SEC_TICKERS


settings = get_settings()


class SecEdgarSource:
    name = "sec_edgar"
    policy = SourcePolicy(polling_interval_seconds=settings.sec_edgar_interval_seconds, min_request_interval_seconds=settings.sec_edgar_request_interval_seconds, max_attempts=settings.source_max_attempts, base_backoff_seconds=settings.source_base_backoff_seconds, max_backoff_seconds=settings.source_max_backoff_seconds, circuit_failure_threshold=settings.circuit_failure_threshold, circuit_cooldown_seconds=settings.circuit_cooldown_seconds)

    def __init__(self, client: SourceHttpClient) -> None:
        self.client = client

    async def fetch(self, *, cursor: str | None, limit: int) -> FetchResult:
        mapping = await self.client.get_json("https://www.sec.gov/files/company_tickers.json")
        by_ticker = {
            str(row.get("ticker") or "").upper(): row
            for row in (mapping.values() if isinstance(mapping, dict) else [])
        }
        observations: list[SourceObservation] = []
        errors: list[dict[str, object]] = []
        per_company = max(1, min(20, limit // max(1, len(SEC_TICKERS)) + 1))
        for ticker in SEC_TICKERS:
            row = by_ticker.get(ticker)
            if not row:
                continue
            cik = int(row["cik_str"])
            try:
                data = await self.client.get_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
            except Exception as exc:
                errors.append({"target": ticker, "error": repr(exc)})
                continue
            recent = ((data.get("filings") or {}).get("recent") or {})
            forms = recent.get("form") or []
            accessions = recent.get("accessionNumber") or []
            filing_dates = recent.get("filingDate") or []
            primary_docs = recent.get("primaryDocument") or []
            count = min(per_company, len(forms), len(accessions), len(filing_dates))
            for idx in range(count):
                form = str(forms[idx])
                accession = str(accessions[idx])
                observed_at = _date_to_datetime(str(filing_dates[idx]))
                primary_doc = str(primary_docs[idx]) if idx < len(primary_docs) else ""
                observations.append(
                    SourceObservation(
                        source=self.name,
                        source_event_id=accession,
                        event_type=f"sec_{form.casefold().replace('-', '_')}",
                        company_name=str(data.get("name") or row.get("title") or ticker),
                        company_domain=None,
                        observed_at=observed_at,
                        identifiers={"ticker": ticker, "sec_cik": str(cik)},
                        payload={
                            "ticker": ticker,
                            "cik": cik,
                            "form": form,
                            "accession_number": accession,
                            "filing_date": str(filing_dates[idx]),
                            "primary_document": primary_doc,
                            "source_event_id": accession,
                            "historical_backfill": True,
                            "historical_window_hours": 720,
                        },
                    )
                )
        observations.sort(key=lambda item: item.observed_at, reverse=True)
        return FetchResult(observations[:limit], metadata={"tickers": SEC_TICKERS, "query_errors": errors})


def _date_to_datetime(value: str) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)
