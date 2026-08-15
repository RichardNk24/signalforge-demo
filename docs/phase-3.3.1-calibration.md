# Phase 3.3.1 — Intelligence Calibration

Phase 3.3 proved that multi-source ingestion and derived intelligence work on real data. Phase 3.3.1 makes the conclusions harder to fool.

## Calibration rules

1. **News is clustered into underlying stories.** Twenty syndicated URLs are observations, not twenty independent stories.
2. **Irrelevant GDELT titles are filtered** using the resolved company identity before market scoring.
3. **Collection coverage is explicit.** Missing historical coverage is never treated as zero activity.
4. **Engineering trend waits for a prior-window baseline.** Until then the direction is `learning` and `change_pct=null`.
5. **Hiring intensity and hiring momentum are separate.** A company can have 700 open roles and still have stable hiring momentum.
6. **ATS snapshots are time-bucketed every 6 hours.** Unchanged job sets still build a real historical baseline without flooding the ledger.
7. **Statuspage updates are collapsed by incident identity.** Risk is scored from unique incidents using impact, recency, duration, and active/resolved state.
8. **First web crawl is a baseline, not a page-change signal.** Only later material fingerprint changes become first-party changes.
9. **Confidence uses independent evidence and coverage, not raw row count.**
10. **Overall momentum is shrunk toward neutral when breadth or coverage is weak.**

## New explainability metadata

Every dimension now exposes:

- `coverage`
- `maturity`: `warming | developing | established`
- `independent_evidence_count`
- raw evidence count
- calibrated measured features

Company profiles expose an `_meta` block with:

- `calibration_version = 3.3.1`
- `data_coverage`
- `signal_maturity`
- `independent_evidence_count`
- `raw_observation_count`
- source/category breadth

## Expected examples

Instead of:

```text
38 current GitHub activity
0 previous activity
+3800%
```

SignalForge now emits:

```text
Engineering activity 58/100
Learning baseline
Previous-window coverage: 0%
change_pct: null
```

Instead of:

```text
20 GDELT URLs = 20 evidence units
Market attention 96/100
```

it can emit:

```text
20 articles
1 independent story
19 syndicated/amplified observations
Market attention calibrated from the story cluster
```

Instead of treating a first website fetch as a change:

```text
first_party_baseline
baseline_only=true
```

and only a later different fingerprint becomes `first_party_page_change`.
