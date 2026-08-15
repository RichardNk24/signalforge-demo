CREATE DATABASE IF NOT EXISTS signalforge;

CREATE TABLE IF NOT EXISTS signalforge.raw_observations
(
    observation_id UUID,
    source LowCardinality(String),
    event_type LowCardinality(String),
    company_id Nullable(UUID),
    company_name String,
    company_domain String,
    observed_at DateTime64(3, 'UTC'),
    ingested_at DateTime64(3, 'UTC'),
    payload String,
    fingerprint FixedString(64),
    processing_ms UInt32
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(observed_at)
ORDER BY (event_type, company_domain, observed_at, observation_id);
