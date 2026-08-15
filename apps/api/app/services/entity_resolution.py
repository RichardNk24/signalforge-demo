from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from enum import StrEnum

from rapidfuzz.fuzz import ratio, token_set_ratio
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.company import Company
from app.models.resolution import CompanyAlias, EntityIdentifier, ResolutionDecision
from app.services.normalization import normalize_company_name, normalize_domain

ALGORITHM_VERSION = "company-resolution-v3.1"
AUTO_MATCH_THRESHOLD = 0.90
PROBABLE_MATCH_THRESHOLD = 0.74
MAX_FUZZY_CANDIDATES = 250


class ResolutionOutcome(StrEnum):
    EXACT = "exact_match"
    PROBABLE = "probable_match"
    CREATED = "created"
    UNRESOLVED = "unresolved"


class FailureReason(StrEnum):
    NO_CANDIDATES = "no_candidates"
    LOW_SCORE = "low_score"
    AMBIGUOUS = "ambiguous_candidates"
    MISSING_IDENTITY = "missing_identity"
    DOMAIN_CONFLICT = "domain_conflict"


@dataclass(slots=True, frozen=True)
class CandidateScore:
    company: Company
    score: float
    name_similarity: float
    token_similarity: float
    domain_exact: bool
    alias_exact: bool
    identifier_matches: tuple[str, ...]

    def explain(self) -> dict[str, object]:
        return {
            "company_id": str(self.company.id),
            "company_name": self.company.canonical_name,
            "company_domain": self.company.domain,
            "score": round(self.score, 4),
            "name_similarity": round(self.name_similarity, 4),
            "token_similarity": round(self.token_similarity, 4),
            "domain_exact": self.domain_exact,
            "alias_exact": self.alias_exact,
            "identifier_matches": list(self.identifier_matches),
        }


@dataclass(slots=True, frozen=True)
class ResolutionResult:
    company: Company | None
    outcome: ResolutionOutcome
    confidence: float
    failure_reason: FailureReason | None
    candidates: tuple[CandidateScore, ...]
    explanation: dict[str, object]


def _normalize_identifier(identifier_type: str, value: str) -> str:
    raw = value.strip()
    if identifier_type == "domain":
        return normalize_domain(raw) or ""
    if identifier_type in {"ticker", "github_org", "company_number"}:
        return raw.casefold().replace(" ", "")
    if identifier_type == "sec_cik":
        return raw.lstrip("0") or "0"
    return raw.casefold()


async def _candidate_companies(
    session: AsyncSession, *, name: str, domain: str | None, identifiers: dict[str, str]
) -> tuple[list[Company], set[uuid.UUID], dict[uuid.UUID, set[str]]]:
    normalized_name = normalize_company_name(name)
    normalized_domain = normalize_domain(domain)
    alias_values = [normalized_name]
    if normalized_domain:
        alias_values.append(normalized_domain)

    alias_rows = (
        await session.execute(select(CompanyAlias.company_id).where(CompanyAlias.normalized_value.in_(alias_values)))
    ).scalars().all()
    alias_company_ids = set(alias_rows)

    identifier_matches: dict[uuid.UUID, set[str]] = {}
    for identifier_type, raw_value in identifiers.items():
        normalized = _normalize_identifier(identifier_type, raw_value)
        if not normalized:
            continue
        rows = (
            await session.execute(
                select(EntityIdentifier.company_id).where(
                    EntityIdentifier.identifier_type == identifier_type,
                    EntityIdentifier.normalized_value == normalized,
                )
            )
        ).scalars().all()
        for company_id in rows:
            identifier_matches.setdefault(company_id, set()).add(identifier_type)

    exact_conditions = []
    if normalized_domain:
        exact_conditions.append(Company.domain == normalized_domain)
    ids = set(alias_company_ids) | set(identifier_matches)
    if ids:
        exact_conditions.append(Company.id.in_(ids))

    candidates: list[Company] = []
    if exact_conditions:
        candidates.extend((await session.execute(select(Company).where(or_(*exact_conditions)))).scalars().all())

    seen = {candidate.id for candidate in candidates}
    fuzzy_pool = (
        await session.execute(select(Company).order_by(Company.created_at.desc()).limit(MAX_FUZZY_CANDIDATES))
    ).scalars().all()
    candidates.extend(company for company in fuzzy_pool if company.id not in seen)
    return candidates, alias_company_ids, identifier_matches


def _score_candidate(
    company: Company,
    *,
    input_name: str,
    input_domain: str | None,
    alias_company_ids: set[uuid.UUID],
    identifier_matches: dict[uuid.UUID, set[str]],
) -> CandidateScore:
    normalized_input_name = normalize_company_name(input_name)
    normalized_company_name = normalize_company_name(company.canonical_name)
    normalized_input_domain = normalize_domain(input_domain)
    normalized_company_domain = normalize_domain(company.domain)

    name_similarity = ratio(normalized_input_name, normalized_company_name) / 100.0
    token_similarity = token_set_ratio(normalized_input_name, normalized_company_name) / 100.0
    domain_exact = bool(normalized_input_domain and normalized_input_domain == normalized_company_domain)
    alias_exact = company.id in alias_company_ids
    matched_identifiers = tuple(sorted(identifier_matches.get(company.id, set())))

    if matched_identifiers:
        # Durable external identifiers are stronger than fuzzy text.
        score = 0.86 + min(0.08, 0.04 * len(matched_identifiers)) + (0.04 * name_similarity)
    elif domain_exact:
        score = 0.68 + (0.20 * name_similarity) + (0.12 * token_similarity)
    elif alias_exact:
        score = 0.60 + (0.24 * name_similarity) + (0.16 * token_similarity)
    elif normalized_input_domain:
        score = (0.52 * name_similarity) + (0.28 * token_similarity)
    else:
        score = (0.56 * name_similarity) + (0.34 * token_similarity)

    return CandidateScore(
        company=company,
        score=min(score, 1.0),
        name_similarity=name_similarity,
        token_similarity=token_similarity,
        domain_exact=domain_exact,
        alias_exact=alias_exact,
        identifier_matches=matched_identifiers,
    )


async def _register_aliases(session: AsyncSession, *, company: Company, name: str, domain: str | None) -> None:
    values: list[tuple[str, str, str]] = [("name", name, normalize_company_name(name))]
    normalized_domain = normalize_domain(domain)
    if normalized_domain:
        values.append(("domain", domain or normalized_domain, normalized_domain))
    for alias_type, raw_value, normalized_value in values:
        if not normalized_value:
            continue
        statement = (
            pg_insert(CompanyAlias)
            .values(company_id=company.id, alias_type=alias_type, raw_value=raw_value, normalized_value=normalized_value)
            .on_conflict_do_nothing(constraint="uq_company_alias_value")
        )
        await session.execute(statement)


async def _register_identifiers(
    session: AsyncSession, *, company: Company, identifiers: dict[str, str], source: str
) -> None:
    for identifier_type, raw_value in identifiers.items():
        normalized = _normalize_identifier(identifier_type, raw_value)
        if not normalized:
            continue
        statement = (
            pg_insert(EntityIdentifier)
            .values(
                company_id=company.id,
                identifier_type=identifier_type,
                raw_value=raw_value,
                normalized_value=normalized,
                source=source,
                confidence=1.0,
            )
            .on_conflict_do_nothing(constraint="uq_entity_identifier_global")
        )
        await session.execute(statement)


async def _create_company(
    session: AsyncSession,
    *,
    name: str,
    domain: str | None,
    identifiers: dict[str, str],
    source: str,
) -> Company:
    company = Company(canonical_name=name.strip(), domain=normalize_domain(domain))
    session.add(company)
    await session.flush()
    await _register_aliases(session, company=company, name=name, domain=domain)
    await _register_identifiers(session, company=company, identifiers=identifiers, source=source)
    return company


def _failure_reason(
    *, best: CandidateScore | None, runner_up: CandidateScore | None, identifiers: dict[str, str], domain: str | None
) -> FailureReason:
    if best is None:
        return FailureReason.MISSING_IDENTITY if not identifiers and not normalize_domain(domain) else FailureReason.NO_CANDIDATES
    margin = best.score - runner_up.score if runner_up else best.score
    if best.score >= PROBABLE_MATCH_THRESHOLD and margin < 0.08:
        return FailureReason.AMBIGUOUS
    if normalize_domain(domain) and best.company.domain and normalize_domain(domain) != normalize_domain(best.company.domain) and best.score >= 0.60:
        return FailureReason.DOMAIN_CONFLICT
    return FailureReason.LOW_SCORE


async def resolve_company(
    session: AsyncSession,
    *,
    observation_id: uuid.UUID,
    name: str,
    domain: str | None,
    identifiers: dict[str, str] | None = None,
    source: str = "unknown",
) -> ResolutionResult:
    identifiers = identifiers or {}
    candidates, alias_company_ids, identifier_matches = await _candidate_companies(
        session, name=name, domain=domain, identifiers=identifiers
    )
    ranked = sorted(
        (
            _score_candidate(
                candidate,
                input_name=name,
                input_domain=domain,
                alias_company_ids=alias_company_ids,
                identifier_matches=identifier_matches,
            )
            for candidate in candidates
        ),
        key=lambda candidate: candidate.score,
        reverse=True,
    )
    best = ranked[0] if ranked else None
    runner_up = ranked[1] if len(ranked) > 1 else None
    margin = (best.score - runner_up.score) if best and runner_up else (best.score if best else 0.0)

    normalized_domain = normalize_domain(domain)
    has_strong_identity = bool(normalized_domain or identifiers)

    if best and best.identifier_matches and best.score >= AUTO_MATCH_THRESHOLD:
        company = best.company
        outcome = ResolutionOutcome.EXACT
        confidence = best.score
        failure_reason = None
        await _register_aliases(session, company=company, name=name, domain=domain)
        await _register_identifiers(session, company=company, identifiers=identifiers, source=source)
    elif best and best.score >= AUTO_MATCH_THRESHOLD and margin >= 0.05:
        company = best.company
        outcome = ResolutionOutcome.EXACT
        confidence = best.score
        failure_reason = None
        await _register_aliases(session, company=company, name=name, domain=domain)
        await _register_identifiers(session, company=company, identifiers=identifiers, source=source)
    elif best and best.score >= PROBABLE_MATCH_THRESHOLD and margin >= 0.08:
        company = best.company
        outcome = ResolutionOutcome.PROBABLE
        confidence = best.score
        failure_reason = None
        await _register_aliases(session, company=company, name=name, domain=domain)
        await _register_identifiers(session, company=company, identifiers=identifiers, source=source)
    elif has_strong_identity and (best is None or best.score < 0.55):
        # Create only when the source gives a durable identity. Never manufacture fake domains.
        company = await _create_company(session, name=name, domain=domain, identifiers=identifiers, source=source)
        outcome = ResolutionOutcome.CREATED
        confidence = 0.99 if normalized_domain else 0.95
        failure_reason = None
    else:
        company = None
        outcome = ResolutionOutcome.UNRESOLVED
        confidence = best.score if best else 0.0
        failure_reason = _failure_reason(best=best, runner_up=runner_up, identifiers=identifiers, domain=domain)

    explanation = {
        "input": {
            "name": name,
            "normalized_name": normalize_company_name(name),
            "domain": domain,
            "normalized_domain": normalized_domain,
            "identifiers": identifiers,
        },
        "thresholds": {"auto_match": AUTO_MATCH_THRESHOLD, "probable_match": PROBABLE_MATCH_THRESHOLD},
        "margin": round(margin, 4),
        "failure_reason": failure_reason.value if failure_reason else None,
        "top_candidates": [candidate.explain() for candidate in ranked[:5]],
    }

    session.add(
        ResolutionDecision(
            observation_id=observation_id,
            company_id=company.id if company else None,
            outcome=outcome.value,
            failure_reason=failure_reason.value if failure_reason else None,
            confidence=confidence,
            algorithm_version=ALGORITHM_VERSION,
            candidate_count=len(ranked),
            explanation_json=json.dumps(explanation, separators=(",", ":")),
        )
    )
    await session.flush()
    return ResolutionResult(
        company=company,
        outcome=outcome,
        confidence=confidence,
        failure_reason=failure_reason,
        candidates=tuple(ranked[:5]),
        explanation=explanation,
    )
