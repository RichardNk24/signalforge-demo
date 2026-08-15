export type Signal = {
  id: string;
  company_id?: string;
  company_name: string;
  company_domain: string | null;
  event_type: string;
  payload: Record<string, unknown>;
  evidence_count: number;
  first_observed_at: string;
  created_at?: string;
};

export type DerivedSignal = {
  id: string;
  company_id: string;
  company_name: string;
  company_domain: string | null;
  signal_type: string;
  score: number;
  confidence: number;
  direction: string;
  headline: string;
  summary: string;
  source_count: number;
  evidence_count: number;
  metrics: Record<string, unknown>;
  evidence: Array<Record<string, unknown>>;
  first_observed_at: string;
  updated_at: string;
};

export type CompanyIntelligence = {
  company_id: string;
  company_name: string;
  company_domain: string | null;
  momentum_score: number;
  confidence: number;
  engineering_score: number;
  hiring_score: number;
  market_score: number;
  corporate_score: number;
  first_party_score: number;
  risk_score: number;
  source_count: number;
  evidence_count: number;
  summary: string;
  dimensions: Record<string, { score?: number; direction?: string; evidence_count?: number; independent_evidence_count?: number; confidence?: number; coverage?: number; maturity?: string; metrics?: Record<string, unknown> } | Record<string, unknown>>;
  evidence: Array<Record<string, unknown>>;
  calculated_at: string;
};

export type IntelligenceQuality = {
  calibration_version: string;
  profiles: number;
  average_data_coverage: number;
  maturity_counts: Record<string, number>;
  raw_observations: number;
  independent_evidence: number;
  evidence_compression_ratio: number;
  news: { relevant_articles: number; independent_stories: number; syndicated_articles: number; filtered_irrelevant: number };
  operations: { raw_status_updates: number; unique_incidents: number; collapsed_updates: number };
};

export type ResolutionDecision = {
  observation_id: string;
  company_id?: string | null;
  company_name: string | null;
  outcome: string;
  failure_reason: string | null;
  confidence: number;
  candidate_count: number;
  algorithm_version: string;
  explanation: Record<string, unknown>;
  created_at?: string;
};

export type Stats = {
  companies: number;
  canonical_signals: number;
  resolution_decisions: number;
  evidence_links: number;
  real_source_events: number;
  intelligence_profiles?: number;
  derived_signals?: number;
  resolution_outcomes: Record<string, number>;
  unresolved_reasons: Record<string, number>;
};

export type SourceRun = {
  id: string;
  source: string;
  status: string;
  fetched_count: number;
  enqueued_count: number;
  skipped_count: number;
  error_count: number;
  requests_attempted: number;
  requests_succeeded: number;
  requests_failed: number;
  retry_count: number;
  rate_limit_count: number;
  latency_ms: number;
  details: Record<string, unknown>;
  started_at: string;
  finished_at: string | null;
};

export type SourceInfo = {
  name: string;
  label?: string;
  category?: string;
  first_party?: boolean;
  mode: string;
  configured: boolean;
  polling_interval_seconds: number;
};

export type SourceHealth = {
  source: string;
  configured: boolean;
  status: string;
  circuit_state: string;
  fetched: number;
  new: number;
  skipped: number;
  errors: number;
  requests_attempted: number;
  requests_succeeded: number;
  requests_failed: number;
  retry_count: number;
  rate_limit_count: number;
  latency_ms: number;
  polling_interval_seconds: number;
  request_interval_seconds: number;
  consecutive_failures: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  rate_limited_until: string | null;
  next_run_at: string | null;
  last_error: string | null;
  last_started_at: string | null;
  last_finished_at: string | null;
  details: Record<string, unknown>;
};

export type View = "overview" | "intelligence" | "sources" | "resolution" | "system";
