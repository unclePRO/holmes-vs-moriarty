// Human-readable display label helpers.
// Raw backend identifiers are preserved inside technical detail drawers & provenance.

const ACRONYMS = new Set(["csv", "sql", "gcs", "gcp", "api", "sla", "url", "id", "http", "iam", "json", "yaml"]);

const DOMAIN_LABELS = {
  data_pipeline: "Data Pipeline",
  schema_contract: "Schema Contract",
  sql_transform: "SQL Transform",
  gcp_service: "Cloud Service (GCP)",
  auth_connectivity: "Auth & Connectivity",
  infra_config: "Infrastructure Config",
  api_dependency: "API Dependency",
  data_quality: "Data Quality",
  app_code: "Application Code",
  other: "Unclassified",
  none: "No Failure Domain",
};

const MODE_LABELS = {
  offline_practice: "Offline Investigation",
  offline: "Offline Investigation",
  gemini: "Hosted AI Investigation",
  hosted: "Hosted AI Investigation",
  unknown: "Mode Unknown",
};

const TOOL_LABELS = {
  read_logs: "Logs",
  read_file_head: "File Excerpt",
  list_files: "Directory Listing",
  read_config: "Configuration",
  read_metrics: "Metrics",
  read_runs: "Run History",
  run_sql: "SQL Query",
  check_schema: "Schema Check",
  git_log: "Git History",
  git_show: "Code Change",
  lineage: "Lineage Graph",
  search_past_incidents: "Past Incidents",
};

const STATUS_LABELS = {
  diagnosed: "Diagnosed",
  false_alarm: "False Alarm",
  inconclusive: "Inconclusive",
  first_affected: "First Affected",
  observed_degraded: "Observed Affected",
  evidenced_healthy: "Verified Healthy",
  unknown: "Unknown",
  supported: "Supported",
  survived: "Supported",
  contradicted: "Ruled Out",
  ruled_out: "Ruled Out",
  not_verified: "Unverified",
  unresolved: "Unverified",
  proposed: "Proposed",
  unavailable: "Unavailable",
  missing: "Missing",
  ok: "Observed",
  partial: "Partial",
  failed: "Failed",
};

const OUTCOME_LABELS = {
  outcome_not_recorded: "Outcome not recorded",
  approved_not_applied: "Approved (not applied)",
  rejected_by_reviewer: "Rejected by reviewer",
  no_remediation_required_false_alarm: "No fix needed (false alarm)",
};

export function humanizeId(raw) {
  if (!raw) return "Unknown";
  const s = String(raw).trim();
  if (s.toLowerCase() === "none") return "None";
  if (s.toLowerCase() === "unknown") return "Unknown";
  return s
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => {
      const low = w.toLowerCase();
      if (ACRONYMS.has(low)) return low.toUpperCase();
      return low.charAt(0).toUpperCase() + low.slice(1);
    })
    .join(" ");
}

export function domainLabel(raw) {
  return DOMAIN_LABELS[String(raw || "").toLowerCase()] || humanizeId(raw);
}

export function modeLabel(raw) {
  return MODE_LABELS[String(raw || "").toLowerCase()] || humanizeId(raw);
}

export function toolLabel(raw) {
  return TOOL_LABELS[String(raw || "").toLowerCase()] || humanizeId(raw);
}

export function statusLabel(raw) {
  const key = String(raw || "unknown").toLowerCase();
  return STATUS_LABELS[key] || humanizeId(key);
}

export function outcomeLabel(raw) {
  return OUTCOME_LABELS[String(raw || "").toLowerCase()] || humanizeId(raw);
}
