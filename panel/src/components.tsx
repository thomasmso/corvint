import type { ReactNode } from "react";
import type { Check, RunStatus } from "./api";

export function Stat({ value, label, tone }: { value: ReactNode; label: string; tone?: "good" | "bad" | "warn" }) {
  return (
    <div>
      <div className={`stat-value ${tone ?? ""}`}>{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

const STATUS_LABEL: Record<RunStatus, string> = {
  running: "running",
  finished: "finished",
  error: "error",
  stopped: "stopped",
};

export function StatusPill({ status }: { status: RunStatus }) {
  return (
    <span className={`pill ${status}`}>
      {status === "running" && <span className="dot pulse" />}
      {STATUS_LABEL[status]}
    </span>
  );
}

export function Callout({ tone, title, children }: { tone?: "good" | "bad" | "warn"; title?: ReactNode; children?: ReactNode }) {
  return (
    <div className={`callout ${tone ?? ""}`}>
      {title && <div className="callout-title">{title}</div>}
      {children && <div className="secondary">{children}</div>}
    </div>
  );
}

export function rewardTone(value: number | null): string {
  if (value === null) return "";
  return value >= 0.8 ? "tone-good" : value >= 0.5 ? "tone-warn" : "tone-bad";
}

/** "MAX-OTHER ×4, MAX-CMP-MISSING ×1" from a list of rule ids. */
export function counted(rules: string[]): string {
  const counts = new Map<string, number>();
  for (const rule of rules) counts.set(rule, (counts.get(rule) ?? 0) + 1);
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([rule, n]) => (n > 1 ? `${rule} ×${n}` : rule))
    .join(", ");
}

const CHECK_MARK: Record<Check["status"], [string, string]> = {
  passed: ["✓", "tone-good"],
  warning: ["!", "tone-warn"],
  failed: ["✗", "tone-bad"],
  skipped: ["–", "faint"],
};

/** The checks before a run starts, one line each, with the cases a warning is about. */
export function Checklist({ checks }: { checks: Check[] | null }) {
  if (checks === null) return <span className="small muted">Running the checks…</span>;
  return (
    <div className="stack small" style={{ gap: 6 }}>
      {checks.map((check) => {
        const [mark, tone] = CHECK_MARK[check.status];
        return (
          <div key={check.name} className="stack" style={{ gap: 2 }}>
            <span>
              <span className={`mono ${tone}`}>{mark}</span> <span className="strong">{check.name}</span>{" "}
              <span className="muted">{check.detail}</span>
            </span>
            {check.items.length > 0 && (
              <ul className="mono" style={{ margin: 0, paddingLeft: 18, maxHeight: 180, overflow: "auto" }}>
                {check.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function Loading({ error }: { error?: string | null }) {
  return <p className={error ? "tone-bad" : "muted"}>{error ?? "Loading…"}</p>;
}
