"use client";

import { useEffect, useMemo, useState } from "react";
import { Icon } from "../components/icons";
import {
  buildTimeBuckets,
  compactNumber,
  countdown,
  formatClock,
  healthLabel,
  healthTone,
  humanInterval,
  pretty,
  relativeTime,
  signalDescription,
  signalTitle,
  sourceDisplay,
  sourceFromSignal,
  sourceTone,
} from "../lib/format";
import type {
  CompanyIntelligence,
  DerivedSignal,
  IntelligenceQuality,
  ResolutionDecision,
  Signal,
  SourceHealth,
  SourceInfo,
  SourceRun,
  Stats,
  View,
} from "../lib/types";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const NAV: Array<{ id: View; label: string; icon: "grid" | "sparkles" | "radio" | "network" | "server" }> = [
  { id: "overview", label: "Overview", icon: "grid" },
  { id: "intelligence", label: "Intelligence", icon: "sparkles" },
  { id: "sources", label: "Sources", icon: "radio" },
  { id: "resolution", label: "Resolution", icon: "network" },
  { id: "system", label: "System", icon: "server" },
];

type SignalFilter = "all" | "github" | "sec_edgar" | "gdelt" | "greenhouse" | "lever" | "ashby" | "rss" | "statuspage";

type ActivityItem = {
  id: string;
  time: string;
  title: string;
  subtitle: string;
  source: string;
  kind: "signal" | "run";
  status?: string;
};

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json() as Promise<T>;
}

export default function Home() {
  const [view, setView] = useState<View>("overview");
  const [signals, setSignals] = useState<Signal[]>([]);
  const [decisions, setDecisions] = useState<ResolutionDecision[]>([]);
  const [intelligence, setIntelligence] = useState<CompanyIntelligence[]>([]);
  const [derivedSignals, setDerivedSignals] = useState<DerivedSignal[]>([]);
  const [intelligenceQuality, setIntelligenceQuality] = useState<IntelligenceQuality | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [runs, setRuns] = useState<SourceRun[]>([]);
  const [sources, setSources] = useState<SourceInfo[]>([]);
  const [sourceHealth, setSourceHealth] = useState<SourceHealth[]>([]);
  const [health, setHealth] = useState("checking");
  const [lastSync, setLastSync] = useState<string | null>(null);
  const [running, setRunning] = useState<string | null>(null);
  const [selectedSignal, setSelectedSignal] = useState<Signal | null>(null);
  const [selectedDerived, setSelectedDerived] = useState<DerivedSignal | null>(null);
  const [selectedSource, setSelectedSource] = useState<SourceHealth | null>(null);
  const [filter, setFilter] = useState<SignalFilter>("all");
  const [query, setQuery] = useState("");
  const [, setTick] = useState(0);

  async function refresh() {
    try {
      const [healthResponse, signalRows, decisionRows, statRows, sourceRows, runRows, healthRows, intelligenceRows, derivedRows, qualityRows] = await Promise.all([
        getJson<{ status: string }>("/health"),
        getJson<Signal[]>("/v1/signals?limit=100"),
        getJson<ResolutionDecision[]>("/v1/resolution-decisions?limit=80"),
        getJson<Stats>("/v1/pipeline-stats"),
        getJson<{ sources: SourceInfo[] }>("/v1/sources"),
        getJson<SourceRun[]>("/v1/source-runs?limit=60"),
        getJson<{ sources: SourceHealth[] }>("/v1/source-health"),
        getJson<CompanyIntelligence[]>("/v1/intelligence/companies?limit=60"),
        getJson<DerivedSignal[]>("/v1/intelligence/feed?limit=80"),
        getJson<IntelligenceQuality>("/v1/intelligence/quality"),
      ]);
      setHealth(healthResponse.status);
      setSignals(signalRows);
      setDecisions(decisionRows);
      setIntelligence(intelligenceRows);
      setDerivedSignals(derivedRows);
      setIntelligenceQuality(qualityRows);
      setStats(statRows);
      setSources(sourceRows.sources ?? []);
      setRuns(runRows);
      setSourceHealth(healthRows.sources ?? []);
      setLastSync(new Date().toISOString());
    } catch {
      setHealth("offline");
    }
  }

  async function runSource(name: string, force = false) {
    setRunning(name);
    try {
      const suffix = force ? "&force=true" : "";
      await fetch(`${API}/v1/sources/${name}/run?limit=120${suffix}`, { method: "POST" });
      await refresh();
    } finally {
      setRunning(null);
    }
  }

  useEffect(() => {
    void refresh();
    const refreshTimer = window.setInterval(() => void refresh(), 5000);
    const clockTimer = window.setInterval(() => setTick((value) => value + 1), 1000);
    return () => {
      window.clearInterval(refreshTimer);
      window.clearInterval(clockTimer);
    };
  }, []);

  const resolved =
    (stats?.resolution_outcomes.exact_match ?? 0) +
    (stats?.resolution_outcomes.probable_match ?? 0) +
    (stats?.resolution_outcomes.created ?? 0);
  const resolutionRate = stats?.resolution_decisions
    ? Math.round((resolved / stats.resolution_decisions) * 100)
    : 0;
  const healthySources = sourceHealth.filter(
    (source) => source.status === "completed" && source.circuit_state === "closed",
  ).length;
  const openCircuits = sourceHealth.filter((source) => source.circuit_state === "open").length;
  const unresolved = stats?.resolution_outcomes.unresolved ?? 0;
  const sparkline = useMemo(() => buildTimeBuckets(signals, 18, 180), [signals]);
  const failureRows = useMemo(
    () => Object.entries(stats?.unresolved_reasons ?? {}).sort((a, b) => b[1] - a[1]),
    [stats],
  );

  const filteredSignals = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return signals.filter((signal) => {
      const source = sourceFromSignal(signal);
      if (filter !== "all" && source !== filter) return false;
      if (!normalizedQuery) return true;
      return [signal.company_name, signal.company_domain ?? "", signalTitle(signal), signal.event_type]
        .join(" ")
        .toLowerCase()
        .includes(normalizedQuery);
    });
  }, [signals, filter, query]);

  const activity = useMemo<ActivityItem[]>(() => {
    const derivedItems: ActivityItem[] = derivedSignals.slice(0, 14).map((signal) => ({
      id: `derived-${signal.id}`,
      time: signal.updated_at,
      title: signal.company_name,
      subtitle: `${signal.headline} · ${signal.evidence_count} evidence`,
      source: "intelligence",
      kind: "signal",
      status: `${Math.round(signal.confidence * 100)}% confidence`,
    }));
    const signalItems: ActivityItem[] = signals.slice(0, 16).map((signal) => ({
      id: `signal-${signal.id}`,
      time: signal.first_observed_at,
      title: signal.company_name,
      subtitle: signalTitle(signal),
      source: sourceFromSignal(signal),
      kind: "signal",
    }));
    const runItems: ActivityItem[] = runs.slice(0, 12).map((run) => ({
      id: `run-${run.id}`,
      time: run.finished_at ?? run.started_at,
      title: `${sourceDisplay(run.source)} sync`,
      subtitle: `${run.enqueued_count} new · ${run.skipped_count} known`,
      source: run.source,
      kind: "run",
      status: run.status,
    }));
    return [...derivedItems, ...signalItems, ...runItems]
      .sort((a, b) => new Date(b.time).getTime() - new Date(a.time).getTime())
      .slice(0, 18);
  }, [signals, runs, derivedSignals]);

  const activeSource = selectedSource
    ? sourceHealth.find((item) => item.source === selectedSource.source) ?? selectedSource
    : null;

  return (
    <main className="shell">
      <div className="product">
        <aside className="rail" aria-label="Primary navigation">
          <button className="logoButton" onClick={() => setView("overview")} aria-label="SignalForge home">
            <LogoMark />
          </button>
          <div className="railNav">
            {NAV.map((item) => (
              <button
                key={item.id}
                className={`railButton ${view === item.id ? "active" : ""}`}
                onClick={() => setView(item.id)}
                aria-label={item.label}
                title={item.label}
              >
                <Icon name={item.icon} />
              </button>
            ))}
          </div>
          <div className="railFooter">
            <button className="railButton" aria-label="Settings" title="Settings">
              <Icon name="settings" />
            </button>
          </div>
        </aside>

        <section className="workspace">
          <header className="header">
            <div className="headerIdentity">
              <div className="headerEyebrow">SignalForge</div>
              <div className="headerTitleRow">
                <h1>{NAV.find((item) => item.id === view)?.label ?? "Overview"}</h1>
                <span className={`healthBadge ${health}`}>
                  <i /> {health === "ok" ? "Live" : pretty(health)}
                </span>
              </div>
            </div>
            <div className="headerActions">
              <div className="searchBox">
                <Icon name="search" />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search companies or signals"
                  aria-label="Search companies or signals"
                />
              </div>
              <button className="topIconButton" aria-label="Notifications">
                <Icon name="bell" />
                <span className="notificationDot" />
              </button>
              <div className="demoAvatar">SF</div>
            </div>
          </header>

          <div className="contentGrid">
            <section className="mainColumn">
              <ActionBar
                view={view}
                onRefresh={() => void refresh()}
                lastSync={lastSync}
                health={health}
              />

              {view === "overview" && (
                <Overview
                  stats={stats}
                  resolutionRate={resolutionRate}
                  healthySources={healthySources}
                  openCircuits={openCircuits}
                  sparkline={sparkline}
                  signals={filteredSignals}
                  filter={filter}
                  setFilter={setFilter}
                  onSignal={setSelectedSignal}
                  intelligence={intelligence}
                  derivedSignals={derivedSignals}
                  onSource={(source) => {
                    const match = sourceHealth.find((item) => item.source === source);
                    if (match) setSelectedSource(match);
                  }}
                />
              )}

              {view === "intelligence" && (
                <IntelligenceView profiles={intelligence} signals={derivedSignals} quality={intelligenceQuality} onSignal={setSelectedDerived} />
              )}

              {view === "sources" && (
                <SourcesView
                  sources={sources}
                  sourceHealth={sourceHealth}
                  runs={runs}
                  running={running}
                  onRun={(name, force) => void runSource(name, force)}
                  onDetails={setSelectedSource}
                />
              )}

              {view === "resolution" && (
                <ResolutionView
                  rate={resolutionRate}
                  unresolved={unresolved}
                  decisions={decisions}
                  failures={failureRows}
                />
              )}

              {view === "system" && (
                <SystemView stats={stats} health={health} sourceHealth={sourceHealth} />
              )}
            </section>

            <aside className="rightPanel">
              <div className="rightPanelHeader">
                <div>
                  <span>Real-time</span>
                  <h2>Live activity</h2>
                </div>
                <span className="livePulse"><i /> streaming</span>
              </div>
              <div className="activityList">
                {activity.length === 0 ? (
                  <div className="emptyActivity">Waiting for the first live event.</div>
                ) : (
                  activity.map((item, index) => (
                    <article className="activityItem" key={item.id}>
                      <div className={`activityNode ${sourceTone(item.source)}`}>
                        {item.kind === "run" ? <Icon name="refresh" /> : <Icon name="zap" />}
                      </div>
                      <div className="activityLine">
                        <div className="activityTop">
                          <strong>{item.title}</strong>
                          <time>{relativeTime(item.time)}</time>
                        </div>
                        <p>{item.subtitle}</p>
                        <div className="activityMeta">
                          <span className={`sourcePill ${sourceTone(item.source)}`}>{sourceDisplay(item.source)}</span>
                          {item.status && <span>{pretty(item.status)}</span>}
                        </div>
                      </div>
                      {index < activity.length - 1 && <span className="timelineStem" />}
                    </article>
                  ))
                )}
              </div>
              <div className="coverageCard">
                <div className="coverageTitle">
                  <div>
                    <span>Coverage</span>
                    <strong>{sourceHealth.length || 4} public sources</strong>
                  </div>
                  <Icon name="layers" />
                </div>
                <div className="coverageRows">
                  {sourceHealth.map((source) => (
                    <button
                      key={source.source}
                      onClick={() => setSelectedSource(source)}
                      className="coverageRow"
                    >
                      <span className={`sourceDot ${sourceTone(source.source)}`} />
                      <strong>{sourceDisplay(source.source)}</strong>
                      <small>{healthLabel(source)}</small>
                    </button>
                  ))}
                </div>
              </div>
            </aside>
          </div>
        </section>
      </div>

      <nav className="mobileNav" aria-label="Mobile navigation">
        {NAV.map((item) => (
          <button key={item.id} onClick={() => setView(item.id)} className={view === item.id ? "active" : ""}>
            <Icon name={item.icon} />
            <span>{item.label}</span>
          </button>
        ))}
      </nav>

      {selectedSignal && (
        <SignalDrawer signal={selectedSignal} onClose={() => setSelectedSignal(null)} />
      )}
      {selectedDerived && (
        <DerivedSignalDrawer signal={selectedDerived} onClose={() => setSelectedDerived(null)} />
      )}
      {activeSource && (
        <SourceDrawer
          source={activeSource}
          running={running === activeSource.source}
          onRun={(force) => void runSource(activeSource.source, force)}
          onClose={() => setSelectedSource(null)}
        />
      )}
    </main>
  );
}

function ActionBar({
  view,
  onRefresh,
  lastSync,
  health,
}: {
  view: View;
  onRefresh: () => void;
  lastSync: string | null;
  health: string;
}) {
  const copy: Record<View, { title: string; description: string }> = {
    overview: {
      title: "Live intelligence",
      description: "Real public observations resolved into an explainable company signal stream.",
    },
    intelligence: {
      title: "Signal intelligence",
      description: "Fuse independent observations into explainable momentum, hiring, engineering and market signals.",
    },
    sources: {
      title: "Source control",
      description: "Operational health, resilience and ingestion provenance for every public connector.",
    },
    resolution: {
      title: "Identity resolution",
      description: "Inspect how noisy observations become durable canonical company identities.",
    },
    system: {
      title: "Pipeline health",
      description: "Follow the real-time data path from the public internet to canonical evidence.",
    },
  };

  return (
    <div className="actionBar">
      <div>
        <div className="pageOverline">{health === "ok" ? "REAL DATA · LIVE" : "SYSTEM STATUS"}</div>
        <h2>{copy[view].title}</h2>
        <p>{copy[view].description}</p>
      </div>
      <div className="actionButtons">
        <span className="lastSync"><Icon name="activity" /> updated {relativeTime(lastSync)}</span>
        <button className="secondaryButton" onClick={onRefresh}>
          <Icon name="refresh" /> Refresh
        </button>
      </div>
    </div>
  );
}

function Overview({
  stats,
  resolutionRate,
  healthySources,
  openCircuits,
  sparkline,
  signals,
  filter,
  setFilter,
  onSignal,
  onSource,
  intelligence,
  derivedSignals,
}: {
  stats: Stats | null;
  resolutionRate: number;
  healthySources: number;
  openCircuits: number;
  sparkline: number[];
  signals: Signal[];
  filter: SignalFilter;
  setFilter: (value: SignalFilter) => void;
  onSignal: (signal: Signal) => void;
  onSource: (source: string) => void;
  intelligence: CompanyIntelligence[];
  derivedSignals: DerivedSignal[];
}) {
  const latest = signals[0];
  const topCompany = intelligence[0];
  const latestDerived = derivedSignals[0];
  return (
    <>
      <section className="metricsGrid">
        <MetricCard
          label="Resolution"
          value={`${resolutionRate}%`}
          delta={`${stats?.resolution_outcomes.exact_match ?? 0} exact matches`}
          tone="green"
          icon="shield"
          chart={<MiniLine values={sparkline} />}
        />
        <MetricCard
          label="Live signals"
          value={compactNumber(stats?.canonical_signals ?? 0)}
          delta={`${stats?.real_source_events ?? 0} source events`}
          tone="blue"
          icon="activity"
          chart={<MiniBars values={sparkline} />}
        />
        <MetricCard
          label="Companies"
          value={compactNumber(stats?.companies ?? 0)}
          delta="canonical identities"
          tone="violet"
          icon="building"
          chart={<MiniArea values={sparkline.map((value, index) => value + Math.floor(index / 4))} />}
        />
        <MetricCard
          label="Source health"
          value={`${healthySources}/${Math.max(healthySources + openCircuits, 4)}`}
          delta={openCircuits ? `${openCircuits} circuit paused` : "all circuits stable"}
          tone={openCircuits ? "amber" : "green"}
          icon="gauge"
          chart={<HealthTicks healthy={healthySources} total={4} />}
        />
        <MetricCard
          label="Evidence"
          value={compactNumber(stats?.evidence_links ?? 0)}
          delta="auditable links"
          tone="slate"
          icon="layers"
          chart={<MiniLine values={sparkline.map((value) => Math.max(0, value - 1))} />}
        />
      </section>

      <section className="featureGrid">
        <article className="momentCard">
          <div className="momentHeader">
            <div>
              <span className="cardEyebrow">Derived intelligence</span>
              <h3>{latestDerived?.company_name ?? topCompany?.company_name ?? latest?.company_name ?? "Waiting for live data"}</h3>
            </div>
            {latestDerived ? <span className="sourcePill violet">{Math.round(latestDerived.confidence * 100)}% confidence</span> : latest && <span className={`sourcePill ${sourceTone(sourceFromSignal(latest))}`}>{sourceDisplay(sourceFromSignal(latest))}</span>}
          </div>
          {latestDerived ? (
            <>
              <p className="momentHeadline">{latestDerived.headline}</p>
              <p className="momentDescription">{latestDerived.summary}</p>
              <div className="momentFooter">
                <div><span>Updated</span><strong>{relativeTime(latestDerived.updated_at)}</strong></div>
                <div><span>Evidence</span><strong>{latestDerived.evidence_count} · {latestDerived.source_count} sources</strong></div>
                <button onClick={() => setFilter("all")}>Explore evidence <Icon name="chevron" /></button>
              </div>
            </>
          ) : latest ? (
            <>
              <p className="momentHeadline">{signalTitle(latest)}</p>
              <p className="momentDescription">{signalDescription(latest)}</p>
              <div className="momentFooter">
                <div><span>Observed</span><strong>{relativeTime(latest.first_observed_at)}</strong></div>
                <div><span>Evidence</span><strong>{latest.evidence_count}</strong></div>
                <button onClick={() => onSignal(latest)}>Inspect signal <Icon name="chevron" /></button>
              </div>
            </>
          ) : (
            <div className="emptyMoment">Run a source connector to populate this intelligence card.</div>
          )}
        </article>

        <article className="sourceSnapshotCard">
          <div className="snapshotHeader">
            <div>
              <span className="cardEyebrow">Signal velocity</span>
              <h3>Last 3 hours</h3>
            </div>
            <span className="snapshotValue">{sparkline.reduce((sum, value) => sum + value, 0)}</span>
          </div>
          <LargeBars values={sparkline} />
          <div className="snapshotLegend">
            <span>−180m</span><span>−90m</span><span>now</span>
          </div>
        </article>
      </section>

      <section className="feedPanel">
        <div className="panelHeader">
          <div>
            <span className="cardEyebrow">Canonical stream</span>
            <h3>What changed</h3>
          </div>
          <div className="filterRow">
            {(["all", "github", "sec_edgar", "gdelt", "greenhouse", "ashby", "lever"] as SignalFilter[]).map((item) => (
              <button
                key={item}
                className={filter === item ? "active" : ""}
                onClick={() => setFilter(item)}
              >
                {item === "all" ? "All" : sourceDisplay(item)}
              </button>
            ))}
          </div>
        </div>
        <div className="signalTable">
          {signals.length === 0 ? (
            <EmptyState title="No matching signals" copy="Try another source filter or wait for the next live observation." />
          ) : (
            signals.slice(0, 24).map((signal) => (
              <button key={signal.id} className="signalRow" onClick={() => onSignal(signal)}>
                <div className={`companyToken ${sourceTone(sourceFromSignal(signal))}`}>
                  {initials(signal.company_name)}
                </div>
                <div className="signalCompany">
                  <strong>{signal.company_name}</strong>
                  <small>{signal.company_domain ?? sourceDisplay(sourceFromSignal(signal))}</small>
                </div>
                <div className="signalHeadline">
                  <strong>{signalTitle(signal)}</strong>
                  <small>{signalDescription(signal)}</small>
                </div>
                <div className="signalMeta">
                  <span className={`sourcePill ${sourceTone(sourceFromSignal(signal))}`}>{sourceDisplay(sourceFromSignal(signal))}</span>
                  <small>{signal.evidence_count} evidence</small>
                </div>
                <time>{relativeTime(signal.first_observed_at)}</time>
                <Icon className="rowChevron" name="chevron" />
              </button>
            ))
          )}
        </div>
      </section>
    </>
  );
}

function IntelligenceView({
  profiles,
  signals,
  quality,
  onSignal,
}: {
  profiles: CompanyIntelligence[];
  signals: DerivedSignal[];
  quality: IntelligenceQuality | null;
  onSignal: (signal: DerivedSignal) => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const active = profiles.find((profile) => profile.company_id === selected) ?? profiles[0] ?? null;
  const activeSignals = active ? signals.filter((signal) => signal.company_id === active.company_id) : [];
  const evidenceSources = active
    ? Array.from(new Set(active.evidence.map((item) => String(item.source ?? "")).filter(Boolean)))
    : [];
  const activeMeta = active ? (active.dimensions._meta ?? {}) as Record<string, unknown> : {};
  const activeCoverage = Number(activeMeta.data_coverage ?? 0);
  const activeMaturity = String(activeMeta.signal_maturity ?? "warming");
  const activeIndependentEvidence = Number(activeMeta.independent_evidence_count ?? 0);
  const dimensions = active
    ? [
        ["Engineering", active.engineering_score, "activity" as const],
        ["Hiring", active.hiring_score, "building" as const],
        ["Market", active.market_score, "radio" as const],
        ["Corporate", active.corporate_score, "database" as const],
        ["First party", active.first_party_score, "sparkles" as const],
        ["Operational risk", active.risk_score, "shield" as const],
      ]
    : [];

  return (
    <>
      <section className="intelligenceHero">
        <div className="intelligenceHeroCopy">
          <span className="cardEyebrow">MULTI-SOURCE FUSION</span>
          <h3>Observation is not intelligence.</h3>
          <p>SignalForge correlates engineering, hiring, market, regulatory and first-party evidence before surfacing a higher-level company signal.</p>
          <div className="intelligenceStats">
            <div><span>Profiles</span><strong>{profiles.length}</strong></div>
            <div><span>Derived signals</span><strong>{signals.length}</strong></div>
            <div><span>Coverage</span><strong>{active ? `${Math.round(activeCoverage * 100)}%` : "—"}</strong></div>
            <div><span>Maturity</span><strong className={`maturityText ${activeMaturity}`}>{active ? pretty(activeMaturity) : "—"}</strong></div>
          </div>
        </div>
        <div className="fusionDiagram" aria-label="Multi-source intelligence flow">
          <div className="fusionSources">
            <span>GitHub</span><span>Jobs</span><span>News</span><span>Filings</span><span>First-party</span>
          </div>
          <div className="fusionCore"><Icon name="sparkles"/><strong>SignalForge</strong><small>correlate · score · explain</small></div>
          <div className="fusionOutput"><strong>{active ? Math.round(active.momentum_score) : 0}</strong><span>momentum</span></div>
        </div>
      </section>

      {quality && (
        <section className="calibrationAudit">
          <div className="calibrationAuditLead"><span className="cardEyebrow">CALIBRATION AUDIT · v{quality.calibration_version}</span><strong>Raw volume is not independent evidence.</strong><p>SignalForge exposes how much evidence was compressed, filtered or collapsed before it influenced a score.</p></div>
          <div className="calibrationAuditMetrics">
            <div><span>Raw observations</span><strong>{compactNumber(quality.raw_observations)}</strong><small>input evidence rows</small></div>
            <div><span>Independent</span><strong>{compactNumber(quality.independent_evidence)}</strong><small>{quality.evidence_compression_ratio.toFixed(1)}× compression</small></div>
            <div><span>News stories</span><strong>{quality.news.independent_stories}</strong><small>{quality.news.syndicated_articles} syndicated · {quality.news.filtered_irrelevant} filtered</small></div>
            <div><span>Incidents</span><strong>{quality.operations.unique_incidents}</strong><small>{quality.operations.collapsed_updates} repeated updates collapsed</small></div>
            <div><span>Avg coverage</span><strong>{Math.round(quality.average_data_coverage * 100)}%</strong><small>{quality.maturity_counts.established ?? 0} established profiles</small></div>
          </div>
        </section>
      )}

      <section className="companyIntelligenceGrid">
        <aside className="companyListPanel">
          <div className="panelHeader"><div><span className="cardEyebrow">Companies</span><h3>Momentum board</h3></div></div>
          <div className="companyRankList">
            {profiles.length === 0 ? (
              <EmptyState title="Waiting for intelligence" copy="The analyzer will build company profiles after source observations are processed." />
            ) : profiles.map((profile, index) => (
              <button key={profile.company_id} className={`companyRankRow ${active?.company_id === profile.company_id ? "active" : ""}`} onClick={() => setSelected(profile.company_id)}>
                <span className="rankIndex">{String(index + 1).padStart(2, "0")}</span>
                <span className="rankIdentity"><strong>{profile.company_name}</strong><small>{profile.source_count} sources · {Number(((profile.dimensions._meta ?? {}) as Record<string, unknown>).independent_evidence_count ?? profile.evidence_count)} independent</small></span>
                <span className={`momentumBadge ${profile.momentum_score >= 60 ? "high" : profile.momentum_score >= 35 ? "mid" : "low"}`}>{Math.round(profile.momentum_score)}</span>
              </button>
            ))}
          </div>
        </aside>

        <article className="companyProfilePanel">
          {!active ? (
            <EmptyState title="No company profile yet" copy="Run public connectors and wait for the intelligence analyzer." />
          ) : (
            <>
              <div className="companyProfileHeader">
                <div><span className="cardEyebrow">COMPANY INTELLIGENCE · CALIBRATED 3.3.1</span><h3>{active.company_name}</h3><p>{active.summary}</p><div className="calibrationMeta"><span><b>{Math.round(activeCoverage * 100)}%</b> coverage</span><span><b>{activeIndependentEvidence}</b> independent evidence</span><span className={`maturityPill ${activeMaturity}`}>{pretty(activeMaturity)}</span></div><div className="sourceEvidenceChips">{evidenceSources.map((source) => <span key={source} className={`sourcePill ${sourceTone(source)}`}>{sourceDisplay(source)}</span>)}</div></div>
                <div className="masterScore"><strong>{Math.round(active.momentum_score)}</strong><span>calibrated momentum</span><small>{Math.round(active.confidence * 100)}% confidence</small></div>
              </div>
              <div className="dimensionGrid">
                {dimensions.map(([label, value, icon], index) => {
                  const keys = ["engineering", "hiring", "market", "corporate", "first_party", "risk"];
                  const detail = (active.dimensions[keys[index]] ?? {}) as Record<string, unknown>;
                  const metrics = (detail.metrics ?? {}) as Record<string, unknown>;
                  const maturity = String(detail.maturity ?? "warming");
                  const direction = String(detail.direction ?? "stable");
                  const descriptor = label === "Market"
                    ? `${Number(metrics.independent_stories ?? 0)} stories · ${Number(metrics.syndicated_articles ?? 0)} syndicated`
                    : label === "Hiring"
                      ? `${Number(metrics.open_jobs ?? 0)} open · intensity ${Math.round(Number(metrics.intensity_score ?? 0))}`
                      : direction === "learning"
                        ? "Learning baseline"
                        : `${Math.round(Number(detail.coverage ?? 0) * 100)}% coverage`;
                  return (
                    <div className={`dimensionCard ${label === "Operational risk" ? "risk" : ""}`} key={String(label)}>
                      <div><span>{label}</span><Icon name={icon as "activity" | "building" | "radio" | "database" | "sparkles" | "shield"}/></div>
                      <strong>{Math.round(Number(value))}</strong>
                      <small className="dimensionDescriptor">{descriptor}</small>
                      <div className="dimensionBar"><span style={{ width: `${Math.min(100, Number(value))}%` }} /></div>
                      <span className={`dimensionMaturity ${maturity}`}>{pretty(maturity)}</span>
                    </div>
                  );
                })}
              </div>
              <div className="derivedSection">
                <div className="panelHeader"><div><span className="cardEyebrow">Explainable outputs</span><h3>Derived signals</h3></div><span className="subtleMeta">updated {relativeTime(active.calculated_at)}</span></div>
                <div className="derivedSignalList">
                  {activeSignals.length === 0 ? <p className="noDerived">No derived signals yet.</p> : activeSignals.map((signal) => (
                    <button key={signal.id} className="derivedSignalRow" onClick={() => onSignal(signal)}>
                      <div className={`derivedIcon ${signal.signal_type === "operational_risk" ? "risk" : ""}`}><Icon name={signal.signal_type === "operational_risk" ? "shield" : "sparkles"}/></div>
                      <div className="derivedCopy"><div><strong>{signal.headline}</strong><time>{relativeTime(signal.updated_at)}</time></div><p>{signal.summary}</p><small>{Number(signal.metrics.independent_evidence_count ?? signal.evidence_count)} independent · {signal.source_count} sources · {Math.round(Number(signal.metrics.coverage ?? 0) * 100)}% coverage · {Math.round(signal.confidence * 100)}% confidence</small></div>
                      <span className={`directionPill ${signal.direction}`}>{signal.direction === "up" ? "↑" : signal.direction === "down" ? "↓" : signal.direction === "learning" ? "◌" : "→"} {signal.direction === "learning" ? "Learning baseline" : pretty(signal.direction)}</span>
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}
        </article>
      </section>
    </>
  );
}

function SourcesView({
  sources,
  sourceHealth,
  runs,
  running,
  onRun,
  onDetails,
}: {
  sources: SourceInfo[];
  sourceHealth: SourceHealth[];
  runs: SourceRun[];
  running: string | null;
  onRun: (name: string, force?: boolean) => void;
  onDetails: (source: SourceHealth) => void;
}) {
  const totalRetries = sourceHealth.reduce((total, source) => total + source.retry_count, 0);
  const totalRateLimits = sourceHealth.reduce((total, source) => total + source.rate_limit_count, 0);
  return (
    <>
      <section className="sourceSummary">
        <SummaryBlock label="Configured" value={`${sourceHealth.filter((source) => source.configured).length}/${sourceHealth.length || 4}`} icon="radio" />
        <SummaryBlock label="Open circuits" value={String(sourceHealth.filter((source) => source.circuit_state === "open").length)} icon="shield" />
        <SummaryBlock label="Retries" value={String(totalRetries)} icon="refresh" />
        <SummaryBlock label="Rate limits" value={String(totalRateLimits)} icon="gauge" />
      </section>

      <section className="sourceCards">
        {sources.map((source) => {
          const live = sourceHealth.find((item) => item.source === source.name);
          const isOpen = live?.circuit_state === "open";
          const requestSuccess = live?.requests_attempted
            ? Math.round(((live.requests_succeeded ?? 0) / live.requests_attempted) * 100)
            : 0;
          return (
            <article className="sourceCard" key={source.name}>
              <div className="sourceCardHeader">
                <div className={`sourceLogo ${sourceTone(source.name)}`}>{sourceDisplay(source.name).slice(0, 2)}</div>
                <div className="sourceName">
                  <strong>{sourceDisplay(source.name)}</strong>
                  <small className="sourceCategory">{pretty(source.category ?? "source")}{source.first_party ? " · first-party" : ""}</small>
                  <span className={`operationalStatus ${healthTone(live)}`}><i />{healthLabel(live)}</span>
                </div>
                <button className="quietIcon" onClick={() => live && onDetails(live)} aria-label={`Inspect ${sourceDisplay(source.name)}`}>
                  <Icon name="eye" />
                </button>
              </div>

              <div className="sourceRequestBar">
                <div style={{ width: `${requestSuccess}%` }} />
              </div>
              <div className="sourceRequestText"><span>Request success</span><strong>{live?.requests_succeeded ?? 0}/{live?.requests_attempted ?? 0}</strong></div>

              <div className="sourceStatGrid">
                <div><span>New</span><strong>{live?.new ?? 0}</strong></div>
                <div><span>Known</span><strong>{live?.skipped ?? 0}</strong></div>
                <div><span>Latency</span><strong>{live?.latency_ms ? `${(live.latency_ms / 1000).toFixed(1)}s` : "—"}</strong></div>
                <div><span>Poll</span><strong>{humanInterval(source.polling_interval_seconds)}</strong></div>
              </div>

              <div className="sourceSchedule">
                <div><span>Last success</span><strong>{relativeTime(live?.last_success_at)}</strong></div>
                <div><span>Next poll</span><strong>{isOpen ? `paused ${countdown(live?.rate_limited_until)}` : countdown(live?.next_run_at)}</strong></div>
              </div>

              {live?.last_error && <p className="sourceErrorLine">{shortError(live.last_error)}</p>}

              <div className="sourceButtons">
                <button className="secondaryButton" onClick={() => live && onDetails(live)}>Details</button>
                <button
                  className="primaryButton"
                  disabled={!source.configured || running !== null}
                  onClick={() => onRun(source.name, isOpen)}
                >
                  <Icon name="play" />
                  {running === source.name ? "Running…" : isOpen ? "Probe source" : "Run now"}
                </button>
              </div>
            </article>
          );
        })}
      </section>

      <section className="runsPanel">
        <div className="panelHeader">
          <div><span className="cardEyebrow">Provenance</span><h3>Recent source runs</h3></div>
          <span className="subtleMeta">Persistent run history</span>
        </div>
        <div className="runTable">
          <div className="runTableHead"><span>Source</span><span>Status</span><span>Fetched</span><span>New</span><span>Known</span><span>Requests</span><span>Latency</span><span>Started</span></div>
          {runs.slice(0, 16).map((run) => (
            <article className="runRow" key={run.id}>
              <span className="runSource"><i className={`sourceDot ${sourceTone(run.source)}`} />{sourceDisplay(run.source)}</span>
              <span><b className={`runStatus ${run.status}`}>{pretty(run.status)}</b></span>
              <span>{run.fetched_count}</span>
              <span>{run.enqueued_count}</span>
              <span>{run.skipped_count}</span>
              <span>{run.requests_succeeded}/{run.requests_attempted}</span>
              <span>{(run.latency_ms / 1000).toFixed(1)}s</span>
              <span>{relativeTime(run.started_at)}</span>
            </article>
          ))}
        </div>
      </section>
    </>
  );
}

function ResolutionView({
  rate,
  unresolved,
  decisions,
  failures,
}: {
  rate: number;
  unresolved: number;
  decisions: ResolutionDecision[];
  failures: Array<[string, number]>;
}) {
  return (
    <>
      <section className="resolutionHero">
        <div className="resolutionRing" style={{ "--score": `${rate * 3.6}deg` } as React.CSSProperties}>
          <div><strong>{rate}%</strong><span>resolved</span></div>
        </div>
        <div className="resolutionCopy">
          <span className="cardEyebrow">company-resolution-v3.1</span>
          <h3>High-confidence identity first.</h3>
          <p>Durable identifiers, domain matches and aliases are preferred before fuzzy similarity. Ambiguous observations stay unresolved rather than contaminating canonical state.</p>
          <div className="resolutionHeroStats">
            <div><span>Decisions</span><strong>{decisions.length}</strong></div>
            <div><span>Unresolved</span><strong>{unresolved}</strong></div>
            <div><span>Failure classes</span><strong>{failures.length}</strong></div>
          </div>
        </div>
      </section>

      <section className="resolutionGrid">
        <article className="resolutionPanel">
          <div className="panelHeader"><div><span className="cardEyebrow">Recent decisions</span><h3>Resolution trace</h3></div></div>
          <div className="decisionList">
            {decisions.slice(0, 30).map((decision) => (
              <article className="decisionRow" key={decision.observation_id}>
                <div className={`decisionIcon ${decision.outcome === "unresolved" ? "bad" : "good"}`}>
                  <Icon name={decision.outcome === "unresolved" ? "network" : "shield"} />
                </div>
                <div className="decisionIdentity">
                  <strong>{decision.company_name ?? "Unresolved observation"}</strong>
                  <small>{decision.failure_reason ? pretty(decision.failure_reason) : `${decision.candidate_count} candidates · ${decision.algorithm_version}`}</small>
                </div>
                <div className="confidenceBar"><div style={{ width: `${Math.round(decision.confidence * 100)}%` }} /></div>
                <strong className="confidenceValue">{Math.round(decision.confidence * 100)}%</strong>
                <span className={`decisionOutcome ${decision.outcome}`}>{pretty(decision.outcome)}</span>
              </article>
            ))}
          </div>
        </article>

        <article className="failurePanel">
          <div className="panelHeader"><div><span className="cardEyebrow">Guardrails</span><h3>Unresolved reasons</h3></div></div>
          {failures.length === 0 ? (
            <div className="cleanState"><Icon name="shield"/><strong>No unresolved failures</strong><p>The current live corpus is resolving without unresolved observations.</p></div>
          ) : (
            <div className="failureRows">
              {failures.map(([reason, count]) => (
                <div key={reason}><span>{pretty(reason)}</span><strong>{count}</strong></div>
              ))}
            </div>
          )}
          <div className="principleCard">
            <Icon name="sparkles" />
            <div><strong>Precision over forced recall</strong><p>SignalForge does not lower confidence thresholds just to make the resolution percentage look better.</p></div>
          </div>
        </article>
      </section>
    </>
  );
}

function SystemView({ stats, health, sourceHealth }: { stats: Stats | null; health: string; sourceHealth: SourceHealth[] }) {
  const nodes = [
    { title: "Public internet", value: stats?.real_source_events ?? 0, icon: "radio" as const, copy: "raw source events" },
    { title: "Identity engine", value: stats?.resolution_decisions ?? 0, icon: "network" as const, copy: "resolution decisions" },
    { title: "Canonical state", value: stats?.companies ?? 0, icon: "database" as const, copy: "companies" },
    { title: "Signal layer", value: stats?.canonical_signals ?? 0, icon: "zap" as const, copy: "canonical events" },
    { title: "Intelligence", value: stats?.derived_signals ?? 0, icon: "sparkles" as const, copy: "derived signals" },
    { title: "Evidence", value: stats?.evidence_links ?? 0, icon: "layers" as const, copy: "auditable links" },
  ];
  return (
    <>
      <section className="pipelinePanel">
        <div className="pipelineHeader">
          <div><span className="cardEyebrow">System topology</span><h3>Observation → identity → signal</h3></div>
          <span className={`healthBadge ${health}`}><i />{health === "ok" ? "All dependencies online" : pretty(health)}</span>
        </div>
        <div className="pipelineFlow">
          {nodes.map((node, index) => (
            <div className="pipelineGroup" key={node.title}>
              <article className="pipelineCard">
                <div className="pipelineIcon"><Icon name={node.icon} /></div>
                <span>{node.title}</span>
                <strong>{compactNumber(node.value)}</strong>
                <small>{node.copy}</small>
              </article>
              {index < nodes.length - 1 && <div className="pipelineArrow"><span /><Icon name="chevron" /></div>}
            </div>
          ))}
        </div>
      </section>

      <section className="systemCards">
        <article>
          <Icon name="refresh" />
          <div><span>Retry policy</span><strong>Exponential backoff + jitter</strong><p>Transient upstream failures are retried without synchronized retry storms.</p></div>
        </article>
        <article>
          <Icon name="shield" />
          <div><span>Circuit breakers</span><strong>Persistent source protection</strong><p>Repeated rate limits pause a source until a controlled recovery probe succeeds.</p></div>
        </article>
        <article>
          <Icon name="network" />
          <div><span>Distributed locks</span><strong>One active run per source</strong><p>Manual and scheduled ingestion cannot overlap the same connector.</p></div>
        </article>
        <article>
          <Icon name="database" />
          <div><span>Canonical state</span><strong>Postgres + ClickHouse</strong><p>Durable identity stays separate from the high-volume immutable observation history.</p></div>
        </article>
      </section>

      <section className="dependencyPanel">
        <div className="panelHeader"><div><span className="cardEyebrow">Upstream status</span><h3>Connector circuits</h3></div></div>
        <div className="dependencyRows">
          {sourceHealth.map((source) => (
            <div key={source.source}>
              <span className={`sourceLogo small ${sourceTone(source.source)}`}>{sourceDisplay(source.source).slice(0, 2)}</span>
              <div><strong>{sourceDisplay(source.source)}</strong><small>{source.circuit_state === "open" ? `Circuit open · ${countdown(source.rate_limited_until)}` : `Next poll ${countdown(source.next_run_at)}`}</small></div>
              <span className={`operationalStatus ${healthTone(source)}`}><i />{healthLabel(source)}</span>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

function MetricCard({ label, value, delta, tone, icon, chart }: { label: string; value: string; delta: string; tone: string; icon: "shield" | "activity" | "building" | "gauge" | "layers"; chart: React.ReactNode }) {
  return (
    <article className={`metricCard ${tone}`}>
      <div className="metricTop"><span>{label}</span><span className="metricIcon"><Icon name={icon} /></span></div>
      <div className="metricValue"><strong>{value}</strong><small>{delta}</small></div>
      <div className="metricChart">{chart}</div>
    </article>
  );
}

function SummaryBlock({ label, value, icon }: { label: string; value: string; icon: "radio" | "shield" | "refresh" | "gauge" }) {
  return <article><span><Icon name={icon} /></span><div><small>{label}</small><strong>{value}</strong></div></article>;
}

function SignalDrawer({ signal, onClose }: { signal: Signal; onClose: () => void }) {
  const source = sourceFromSignal(signal);
  const payloadRows = Object.entries(signal.payload).filter(([, value]) => value !== null && value !== undefined && value !== "");
  return (
    <div className="drawerBackdrop" onClick={onClose}>
      <aside className="drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawerTop">
          <div><span className="cardEyebrow">Signal detail</span><h2>{signal.company_name}</h2></div>
          <button onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="drawerHero">
          <span className={`sourcePill ${sourceTone(source)}`}>{sourceDisplay(source)}</span>
          <h3>{signalTitle(signal)}</h3>
          <p>{signalDescription(signal)}</p>
          <div className="drawerHeroMeta"><span><Icon name="activity" /> {relativeTime(signal.first_observed_at)}</span><span><Icon name="layers" /> {signal.evidence_count} evidence</span></div>
        </div>
        <section className="detailSection">
          <div className="detailSectionTitle"><span>Canonical identity</span><Icon name="building" /></div>
          <div className="detailRows">
            <div><span>Company</span><strong>{signal.company_name}</strong></div>
            <div><span>Domain</span><strong>{signal.company_domain ?? "not supplied"}</strong></div>
            <div><span>Event type</span><strong>{pretty(signal.event_type)}</strong></div>
            <div><span>Observed</span><strong>{new Date(signal.first_observed_at).toLocaleString()}</strong></div>
          </div>
        </section>
        <section className="detailSection">
          <div className="detailSectionTitle"><span>Evidence payload</span><Icon name="database" /></div>
          <div className="payloadRows">
            {payloadRows.map(([key, value]) => (
              <div key={key}><span>{pretty(key)}</span><strong>{formatPayloadValue(value)}</strong></div>
            ))}
          </div>
        </section>
        {typeof signal.payload.url === "string" && (
          <a className="drawerLink" href={signal.payload.url} target="_blank" rel="noreferrer">Open original source <Icon name="external" /></a>
        )}
      </aside>
    </div>
  );
}

function DerivedSignalDrawer({ signal, onClose }: { signal: DerivedSignal; onClose: () => void }) {
  const metricRows = Object.entries(signal.metrics ?? {});
  return (
    <div className="drawerBackdrop" onClick={onClose}>
      <aside className="drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawerTop">
          <div><span className="cardEyebrow">Why this signal?</span><h2>{signal.company_name}</h2></div>
          <button onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="intelligenceDrawerHero">
          <div className="intelligenceScore"><strong>{Math.round(signal.score)}</strong><span>signal score</span></div>
          <div><span className={`directionPill ${signal.direction}`}>{signal.direction === "up" ? "↑" : signal.direction === "down" ? "↓" : signal.direction === "learning" ? "◌" : "→"} {signal.direction === "learning" ? "Learning baseline" : pretty(signal.direction)}</span><h3>{signal.headline}</h3><p>{signal.summary}</p></div>
        </div>
        <div className="sourceDrawerStats intelligenceDrawerStats">
          <div><span>Confidence</span><strong>{Math.round(signal.confidence * 100)}%</strong></div>
          <div><span>Sources</span><strong>{signal.source_count}</strong></div>
          <div><span>Independent</span><strong>{Number(signal.metrics.independent_evidence_count ?? signal.evidence_count)}</strong></div>
          <div><span>Coverage</span><strong>{Math.round(Number(signal.metrics.coverage ?? 0) * 100)}%</strong></div>
        </div>
        {metricRows.length > 0 && (
          <section className="detailSection">
            <div className="detailSectionTitle"><span>Measured features</span><Icon name="gauge" /></div>
            <div className="payloadRows">
              {metricRows.map(([key, value]) => <div key={key}><span>{pretty(key)}</span><strong>{formatPayloadValue(value)}</strong></div>)}
            </div>
          </section>
        )}
        <section className="detailSection">
          <div className="detailSectionTitle"><span>Evidence timeline</span><Icon name="layers" /></div>
          <div className="intelligenceEvidenceList">
            {signal.evidence.length === 0 ? <p className="noDerived">No evidence attached.</p> : signal.evidence.map((item, index) => (
              <article key={`${String(item.observation_id ?? item.source ?? "evidence")}-${index}`}>
                <span className={`sourcePill ${sourceTone(String(item.source ?? "intelligence"))}`}>{sourceDisplay(String(item.source ?? "intelligence"))}</span>
                <div><strong>{String(item.headline ?? pretty(String(item.event_type ?? "observation")))}</strong><small>{pretty(String(item.source_category ?? "evidence"))} · {relativeTime(typeof item.observed_at === "string" ? item.observed_at : null)}</small>{typeof item.url === "string" && item.url ? <a className="evidenceLink" href={item.url} target="_blank" rel="noreferrer">Open source <Icon name="external" /></a> : null}</div>
              </article>
            ))}
          </div>
        </section>
      </aside>
    </div>
  );
}

function SourceDrawer({ source, running, onRun, onClose }: { source: SourceHealth; running: boolean; onRun: (force: boolean) => void; onClose: () => void }) {
  const queryErrors = Array.isArray(source.details?.query_errors) ? source.details.query_errors as Array<Record<string, unknown>> : [];
  return (
    <div className="drawerBackdrop" onClick={onClose}>
      <aside className="drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawerTop">
          <div><span className="cardEyebrow">Source runtime</span><h2>{sourceDisplay(source.source)}</h2></div>
          <button onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="sourceDrawerHero">
          <div className={`sourceLogo large ${sourceTone(source.source)}`}>{sourceDisplay(source.source).slice(0, 2)}</div>
          <div><span className={`operationalStatus ${healthTone(source)}`}><i />{healthLabel(source)}</span><p>{source.circuit_state === "open" ? `Circuit is paused until ${countdown(source.rate_limited_until)}.` : "Connector is available for scheduled and operator-triggered runs."}</p></div>
        </div>
        <div className="sourceDrawerStats">
          <div><span>Requests</span><strong>{source.requests_succeeded}/{source.requests_attempted}</strong></div>
          <div><span>Retries</span><strong>{source.retry_count}</strong></div>
          <div><span>Rate limits</span><strong>{source.rate_limit_count}</strong></div>
          <div><span>Latency</span><strong>{(source.latency_ms / 1000).toFixed(2)}s</strong></div>
          <div><span>Last success</span><strong>{relativeTime(source.last_success_at)}</strong></div>
          <div><span>Next run</span><strong>{countdown(source.next_run_at)}</strong></div>
          <div><span>Poll cadence</span><strong>{humanInterval(source.polling_interval_seconds)}</strong></div>
          <div><span>Circuit</span><strong>{pretty(source.circuit_state)}</strong></div>
        </div>
        {source.last_error && <div className="errorBox"><span>Last upstream error</span><p>{shortError(source.last_error, 300)}</p></div>}
        {queryErrors.length > 0 && (
          <section className="detailSection">
            <div className="detailSectionTitle"><span>Query failures</span><Icon name="gauge" /></div>
            <div className="queryErrorList">
              {queryErrors.slice(0, 8).map((error, index) => <div key={`${String(error.target)}-${index}`}><strong>{String(error.target ?? "request")}</strong><p>{shortError(String(error.error ?? "unknown error"), 180)}</p></div>)}
            </div>
          </section>
        )}
        <button className="drawerAction" disabled={running || !source.configured} onClick={() => onRun(source.circuit_state === "open")}><Icon name="play" />{running ? "Running source…" : source.circuit_state === "open" ? "Run recovery probe" : "Run source now"}</button>
      </aside>
    </div>
  );
}

function EmptyState({ title, copy }: { title: string; copy: string }) {
  return <div className="emptyState"><Icon name="activity" /><strong>{title}</strong><p>{copy}</p></div>;
}

function MiniLine({ values }: { values: number[] }) {
  const points = normalizePoints(values, 114, 36, 3);
  return <svg viewBox="0 0 120 42" preserveAspectRatio="none"><path className="chartGuide" d="M3 30H117"/><polyline className="chartStroke" points={points} /></svg>;
}

function MiniArea({ values }: { values: number[] }) {
  const points = normalizePoints(values, 114, 32, 5);
  const fillPoints = `3,37 ${points} 117,37`;
  return <svg viewBox="0 0 120 42" preserveAspectRatio="none"><polygon className="chartArea" points={fillPoints}/><polyline className="chartStroke" points={points}/></svg>;
}

function MiniBars({ values }: { values: number[] }) {
  const max = Math.max(1, ...values);
  return <div className="miniBars">{values.slice(-14).map((value, index) => <i key={index} style={{ height: `${Math.max(10, (value / max) * 100)}%` }} />)}</div>;
}

function LargeBars({ values }: { values: number[] }) {
  const max = Math.max(1, ...values);
  return <div className="largeBars">{values.map((value, index) => <i key={index} className={index >= values.length - 4 ? "recent" : ""} style={{ height: `${Math.max(7, (value / max) * 100)}%` }}><span>{value || ""}</span></i>)}</div>;
}

function HealthTicks({ healthy, total }: { healthy: number; total: number }) {
  return <div className="healthTicks">{Array.from({ length: total }, (_, index) => <i key={index} className={index < healthy ? "on" : ""} />)}</div>;
}

function LogoMark() {
  return <svg viewBox="0 0 34 34" aria-hidden="true"><path d="M8 22.5 14 11l3.2 7L21 9l5 13.5"/><path d="M8 26h18"/></svg>;
}

function normalizePoints(values: number[], width: number, height: number, offset: number) {
  if (!values.length) return "";
  const max = Math.max(1, ...values);
  const step = width / Math.max(1, values.length - 1);
  return values.map((value, index) => `${offset + index * step},${offset + height - (value / max) * height}`).join(" ");
}

function initials(value: string) {
  const words = value.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "SF";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0] ?? ""}${words[1][0] ?? ""}`.toUpperCase();
}

function shortError(value: string, limit = 150) {
  return value.replaceAll("HTTPStatusError", "HTTP").replaceAll("\\n", " ").slice(0, limit);
}

function formatPayloadValue(value: unknown) {
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}
