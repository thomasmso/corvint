// Types and calls for the panel's API (src/adtech_agents/panel/server.py).

export type RunStatus = "running" | "finished" | "error" | "stopped";

export interface RunSummary {
  id: string;
  kind: "e2e" | "eval";
  title: string;
  models: string[];
  status: RunStatus;
  started_at: string | null;
  duration_s: number | null;
  trials: number | null;
  passed: number | null;
  reward: number | null;
  cost_usd: number | null;
}

export interface RunSettings {
  case_id: string | null;
  repo: string | null;
  auditor: string;
  auditor_model: string | null;
  board: boolean;
  admon_model: string | null;
  latency_ms: number;
}

export interface CaseScore {
  case_id: string;
  tp: number;
  fp: number;
  fn: number;
  error: string | null;
  false_positives: string[];
  missed: string[];
}

export interface Usage {
  turns: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
}

export interface RunRecord {
  id: string;
  settings: RunSettings;
  status: RunStatus;
  step: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  findings: number | null;
  score: CaseScore | null;
  usage: Record<string, Usage>;
  cost_usd: number | null;
}

export interface Ref {
  type: "rule" | "file" | "account";
  value: string;
  detail: string | null;
}

export type Member = "auditor" | "admon" | "user";

export interface BoardMessage {
  id: string;
  timestamp: string;
  run_id: string;
  sender: Member;
  recipient: Member | "all";
  kind: "question" | "answer" | "claim" | "verdict" | "status" | "note";
  body: string;
  refs: Ref[];
  reply_to: string | null;
  waited_ms: number | null;
}

export interface Evidence {
  file_path: string;
  line_start: number | null;
  line_end: number | null;
  description: string;
}

export interface Finding {
  rule_id: string;
  subject: string | null;
  title: string;
  severity: string;
  description: string;
  evidence: Evidence[];
  recommendation: string;
}

export interface AuditReport {
  summary: string;
  findings: Finding[];
}

export interface RunDetail {
  record: RunRecord;
  board: BoardMessage[];
  report: AuditReport | null;
}

export interface TrialRow {
  trial: string;
  case_id: string;
  reward: number | null;
  passed: boolean | null;
  missed: string[];
  false_positives: string[];
  error: string | null;
  cost_usd: number | null;
  duration_s: number | null;
}

export type SuiteName = "real-world" | "board" | "fixtures" | "admon";

export interface SuiteSettings {
  suite: SuiteName;
  oracle: boolean;
  auditor: string;
  model: string | null;
  case_ids: string[];
  concurrency: number;
  attempts: number;
}

export interface SuiteRecord {
  id: string;
  settings: SuiteSettings;
  status: RunStatus;
  step: string;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  tasks: number | null;
}

export interface JobDetail {
  summary: RunSummary;
  suite: string;
  agent: string;
  auditor: string | null;
  trials: TrialRow[];
  launch: SuiteRecord | null;
}

export interface CaseOption {
  case_id: string;
  description: string;
}

export interface Options {
  cases: CaseOption[];
  suites: Record<SuiteName, string[]>;
  models: string[];
  default_model: string;
  admon_model: string;
  cost_per_audit: Record<string, number>;
  cost_per_question: Record<string, number>;
  auditors: string[];
}

export interface Check {
  name: string;
  status: "passed" | "warning" | "failed" | "skipped";
  detail: string;
  items: string[];
}

export interface AppRecord {
  status: "running" | "shown" | "not_shown" | "error" | "stopped";
  /** The integration agent fixed the run's findings before the build. */
  fix: boolean;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface AppDetail {
  /** Why this run's app cannot run on the emulator, or null. */
  problem: string | null;
  record: AppRecord | null;
  step: string | null;
  log: string[];
  screen: boolean;
  fix: FixReport | null;
  /** `git diff` of the integration agent's edits. */
  diff: string | null;
}

export interface FixReport {
  summary: string;
  fixed: { rule_id: string; change: string }[];
  not_fixed: string[];
}

const NO_SERVER = "The panel server is not running. Start it with `adtech panel`, then reload.";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Error(NO_SERVER);
  }
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    // The dev server's proxy answers with an empty body when the panel server is down
    const down = !text || [502, 503, 504].includes(response.status);
    throw new Error(down ? NO_SERVER : `${response.status} ${response.statusText}: not a JSON reply`);
  }
  if (!response.ok) {
    throw new Error(data.error ?? `${response.status} ${response.statusText}`);
  }
  return data as T;
}

const post = (body?: unknown): RequestInit => ({
  method: "POST",
  // The server refuses POSTs without this header, which other sites cannot send.
  headers: { "Content-Type": "application/json", "X-Corvint-Panel": "1" },
  body: JSON.stringify(body ?? {}),
});

export const api = {
  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: string) => request<RunDetail>(`/api/runs/${encodeURIComponent(id)}`),
  job: (name: string) => request<JobDetail>(`/api/jobs/${encodeURIComponent(name)}`),
  options: () => request<Options>("/api/options"),
  start: (settings: RunSettings) => request<RunRecord>("/api/runs", post(settings)),
  startSuite: (settings: SuiteSettings) => request<SuiteRecord>("/api/suites", post(settings)),
  runChecks: (settings: RunSettings) => request<{ checks: Check[] }>("/api/runs/checks", post(settings)),
  suiteChecks: (settings: SuiteSettings) => request<{ checks: Check[] }>("/api/suites/checks", post(settings)),
  stop: (id: string) => request<{ stopping: boolean }>(`/api/runs/${encodeURIComponent(id)}/stop`, post()),
  events: (id: string) => new EventSource(`/api/runs/${encodeURIComponent(id)}/events`),
  app: (id: string) => request<AppDetail>(`/api/runs/${encodeURIComponent(id)}/app`),
  startApp: (id: string, fix = false) => request<AppRecord>(`/api/runs/${encodeURIComponent(id)}/app`, post({ fix })),
  stopApp: (id: string) => request<{ stopping: boolean }>(`/api/runs/${encodeURIComponent(id)}/app/stop`, post()),
  screen: (id: string, version: string) =>
    `/api/runs/${encodeURIComponent(id)}/app/screen.png?v=${encodeURIComponent(version)}`,
};
