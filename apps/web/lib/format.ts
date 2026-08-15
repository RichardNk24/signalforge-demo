import type { Signal, SourceHealth } from "./types";

export function pretty(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

export function compactNumber(value: number) {
  return new Intl.NumberFormat("en", {
    notation: value >= 1000 ? "compact" : "standard",
    maximumFractionDigits: 1,
  }).format(value);
}

export function relativeTime(value: string | null | undefined) {
  if (!value) return "never";
  const delta = Math.max(0, Date.now() - new Date(value).getTime());
  const seconds = Math.floor(delta / 1000);
  if (seconds < 15) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export function countdown(value: string | null | undefined) {
  if (!value) return "—";
  const seconds = Math.max(0, Math.ceil((new Date(value).getTime() - Date.now()) / 1000));
  if (seconds <= 0) return "due now";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.ceil(seconds / 60)}m`;
  return `${Math.ceil(seconds / 3600)}h`;
}

export function humanInterval(seconds: number) {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

export function sourceFromSignal(signal: Signal) {
  if (signal.event_type.startsWith("github_")) return "github";
  if (signal.event_type.startsWith("sec_")) return "sec_edgar";
  if (signal.event_type.includes("news")) return "gdelt";
  if (signal.event_type.startsWith("companies_house_")) return "companies_house";
  if (signal.event_type === "job_posting" || signal.event_type === "hiring_snapshot") return String(signal.payload.ats ?? "talent");
  if (signal.event_type === "first_party_update") return "rss";
  if (signal.event_type === "service_incident") return "statuspage";
  if (signal.event_type === "first_party_page_change") return "first_party_web";
  if (signal.event_type === "corporate_registry_snapshot") return "opencorporates";
  return "stream";
}

export function signalTitle(signal: Signal) {
  const payload = signal.payload;
  if (typeof payload.title === "string" && payload.title.trim()) return payload.title;
  if (signal.event_type.startsWith("sec_")) {
    const form = String(payload.form ?? signal.event_type.replace("sec_", "").toUpperCase());
    return `${form} filing published`;
  }
  if (signal.event_type.startsWith("github_")) {
    const repo = String(payload.repo ?? "repository activity");
    const action = payload.action ? ` · ${String(payload.action)}` : "";
    return `${repo}${action}`;
  }
  return pretty(signal.event_type);
}

export function signalDescription(signal: Signal) {
  const source = sourceFromSignal(signal);
  if (source === "github") {
    const size = Number(signal.payload.distinct_size ?? 0);
    return size > 0
      ? `${size} distinct commit${size === 1 ? "" : "s"} observed in the latest public event.`
      : "New public repository activity was observed and linked to this company.";
  }
  if (source === "sec_edgar") {
    const date = String(signal.payload.filing_date ?? "");
    return date ? `A new public SEC filing dated ${date} was linked to the canonical company.` : "A new SEC filing was linked to the canonical company.";
  }
  if (source === "gdelt") {
    const publisher = String(signal.payload.publisher_domain ?? "a public news source");
    return `Public coverage detected via ${publisher}.`;
  }
  if (["greenhouse", "lever", "ashby"].includes(source)) {
    if (signal.event_type === "hiring_snapshot") return `${Number(signal.payload.open_jobs ?? 0)} currently published roles observed via ${sourceDisplay(source)}.`;
    return `${String(signal.payload.title ?? "A published role")} was observed on the company's public job board.`;
  }
  if (source === "rss" || source === "first_party_web") return "A first-party company update was observed directly from the company's own web presence.";
  if (source === "statuspage") return `First-party service incident: ${String(signal.payload.status ?? "status update")}.`;
  return "A new canonical market observation was linked to this company.";
}

export function sourceDisplay(source: string) {
  if (source === "sec_edgar") return "SEC EDGAR";
  if (source === "gdelt") return "GDELT";
  if (source === "github") return "GitHub";
  if (source === "companies_house") return "Companies House";
  if (source === "greenhouse") return "Greenhouse";
  if (source === "lever") return "Lever";
  if (source === "ashby") return "Ashby";
  if (source === "rss") return "First-party RSS";
  if (source === "statuspage") return "Statuspage";
  if (source === "first_party_web") return "Company Web";
  if (source === "opencorporates") return "OpenCorporates";
  if (source === "intelligence") return "SignalForge";
  return pretty(source);
}

export function sourceTone(source: string) {
  if (source === "github") return "violet";
  if (source === "sec_edgar") return "amber";
  if (source === "gdelt") return "blue";
  if (source === "companies_house") return "mint";
  if (["greenhouse", "lever", "ashby"].includes(source)) return "green";
  if (source === "rss" || source === "first_party_web") return "mint";
  if (source === "statuspage") return "rose";
  if (source === "opencorporates") return "blue";
  if (source === "intelligence") return "violet";
  return "slate";
}

export function healthLabel(source: SourceHealth | undefined) {
  if (!source) return "Idle";
  if (!source.configured) return "Needs config";
  if (source.circuit_state === "open") return source.rate_limit_count > 0 ? "Rate limited" : "Circuit open";
  if (source.status === "already_running") return "Running";
  if (source.status === "failed") return "Failed";
  if (source.status === "degraded") return "Degraded";
  if (source.status === "completed") return "Healthy";
  return pretty(source.status);
}

export function healthTone(source: SourceHealth | undefined) {
  if (!source) return "idle";
  if (!source.configured) return "idle";
  if (source.circuit_state === "open" || source.status === "failed") return "failed";
  if (source.status === "degraded" || source.rate_limit_count > 0) return "degraded";
  if (source.status === "completed") return "healthy";
  if (source.status === "already_running") return "running";
  return "idle";
}

export function buildTimeBuckets(signals: Signal[], bucketCount = 18, windowMinutes = 180) {
  const now = Date.now();
  const bucketWidth = (windowMinutes * 60 * 1000) / bucketCount;
  const start = now - windowMinutes * 60 * 1000;
  const buckets = Array.from({ length: bucketCount }, () => 0);
  for (const signal of signals) {
    const timestamp = new Date(signal.first_observed_at).getTime();
    if (Number.isNaN(timestamp) || timestamp < start || timestamp > now) continue;
    const index = Math.min(bucketCount - 1, Math.floor((timestamp - start) / bucketWidth));
    buckets[index] += 1;
  }
  return buckets;
}

export function formatClock(value: string | null | undefined) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}
