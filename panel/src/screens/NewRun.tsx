import { useEffect, useRef, useState } from "react";
import { api, type Check, type Options, type RunSettings } from "../api";
import { go } from "../App";
import { Callout, Checklist, Loading, Stat } from "../components";
import { money } from "../format";

export const DEFAULT = "";
export const AUDITOR_HINTS: Record<string, string> = {
  platform: "One auditor per platform (iOS or Android), with that platform's procedure and rule wording.",
  consolidated: "One auditor for both platforms, with both procedures in one prompt.",
  baseline:
    "\"Find any MAX integration errors\" with code search, bare rule IDs and our requirements (newest SDK, required adapters, consent); no procedure or rule titles.",
};

/** The two kinds of new run, as tabs above either form. */
export function NewTabs({ current }: { current: "e2e" | "suite" }) {
  return (
    <div className="row">
      <h2>New</h2>
      <nav className="nav">
        <a href="#/new" className={current === "e2e" ? "active" : ""}>
          End-to-end run
        </a>
        <a href="#/new/suite" className={current === "suite" ? "active" : ""}>
          Eval suite
        </a>
      </nav>
    </div>
  );
}

/**
 * The checks before a start, run when Start is pressed. `checksFor(settings)` is undefined
 * until then or once the form changes (so the confirmation always matches the form), and null
 * while the checks run.
 */
export function useChecks<S>(fetchChecks: (settings: S) => Promise<{ checks: Check[] }>) {
  const [state, setState] = useState<{ key: string; checks: Check[] | null } | null>(null);
  const latest = useRef<string | null>(null);
  return {
    run(settings: S) {
      const key = JSON.stringify(settings);
      latest.current = key;
      setState({ key, checks: null });
      fetchChecks(settings).then(
        ({ checks }) => latest.current === key && setState({ key, checks }),
        (e: Error) =>
          latest.current === key &&
          setState({ key, checks: [{ name: "Checks", status: "warning", detail: `Could not run them: ${e.message}`, items: [] }] }),
      );
    },
    checksFor(settings: S): Check[] | null | undefined {
      return state && state.key === JSON.stringify(settings) ? state.checks : undefined;
    },
    cancel() {
      latest.current = null;
      setState(null);
    },
  };
}

export function ConfirmButton({ checks, starting, onClick }: { checks: Check[] | null; starting: boolean; onClick: () => void }) {
  const failed = checks?.some((c) => c.status === "failed");
  const warned = checks?.some((c) => c.status === "warning");
  const label = starting
    ? "Starting…"
    : checks === null
      ? "Checking…"
      : failed
        ? "Fix the failed checks first"
        : warned
          ? "Start anyway"
          : "Confirm and start";
  return (
    <button className="primary" disabled={starting || checks === null || failed} onClick={onClick}>
      {label}
    </button>
  );
}

/** The demo case: listed first and chosen by default. */
const FIRST_CASE = "spd_android_max_multi_fixable";

export default function NewRun() {
  const [options, setOptions] = useState<Options | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState<"case" | "repo">("case");
  const [caseId, setCaseId] = useState(FIRST_CASE);
  const [repo, setRepo] = useState("");
  const [auditor, setAuditor] = useState("platform");
  const [auditorModel, setAuditorModel] = useState(DEFAULT);
  const [board, setBoard] = useState(true);
  const [admonModel, setAdmonModel] = useState(DEFAULT);
  const [latencyMs, setLatencyMs] = useState(5000);
  const review = useChecks(api.runChecks);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    api.options().then(setOptions, (e: Error) => setError(e.message));
  }, []);

  if (!options) return <Loading error={error} />;

  const auditorResolved = auditorModel || options.default_model;
  const admonResolved = admonModel || options.admon_model;
  const auditCost = options.cost_per_audit[auditorResolved];
  const estimate = auditCost === undefined ? null : auditCost;
  const settings: RunSettings = {
    case_id: source === "case" ? caseId : null,
    repo: source === "repo" ? repo.trim() : null,
    auditor,
    auditor_model: auditorModel || null,
    board,
    admon_model: board ? admonModel || null : null,
    latency_ms: latencyMs,
  };
  const checks = review.checksFor(settings);

  const start = () => {
    setStarting(true);
    setError(null);
    api.start(settings).then(
      (record) => go("run", record.id),
      (e: Error) => {
        setError(e.message);
        setStarting(false);
        review.cancel();
      },
    );
  };

  const modelSelect = (value: string, onChange: (v: string) => void, fallback: string) => (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value={DEFAULT}>Default ({fallback})</option>
      {options.models
        .filter((m) => m !== fallback)
        .map((m) => (
          <option key={m} value={m}>
            {m}
          </option>
        ))}
    </select>
  );

  return (
    <div className="grid-detail">
      <div className="stack" style={{ gap: 16, maxWidth: 640 }}>
        <NewTabs current="e2e" />
        <div className="row">
          <label className="check">
            <input type="radio" checked={source === "case"} onChange={() => setSource("case")} /> Real-world case
          </label>
          <label className="check">
            <input type="radio" checked={source === "repo"} onChange={() => setSource("repo")} /> Local project
          </label>
        </div>
        {source === "case" ? (
          <label className="field">
            Case
            <select value={caseId} onChange={(e) => setCaseId(e.target.value)}>
              {[...options.cases]
                .sort((a, b) => Number(b.case_id === FIRST_CASE) - Number(a.case_id === FIRST_CASE))
                .map((c) => (
                  <option key={c.case_id} value={c.case_id}>
                    {c.case_id}
                  </option>
                ))}
            </select>
            <span className="muted">{options.cases.find((c) => c.case_id === caseId)?.description}</span>
          </label>
        ) : (
          <label className="field">
            Project directory (absolute path; audited read-only)
            <input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="/Users/you/Projects/MyGame" />
          </label>
        )}
        <div className="grid-2">
          <label className="field">
            Auditor model
            {modelSelect(auditorModel, setAuditorModel, options.default_model)}
          </label>
          <label className="field">
            Auditor mode
            <select value={auditor} onChange={(e) => setAuditor(e.target.value)}>
              {options.auditors.map((a) => (
                <option key={a}>{a}</option>
              ))}
            </select>
            <span className="muted">{AUDITOR_HINTS[auditor]}</span>
          </label>
        </div>
        <label className="check">
          <input type="checkbox" checked={board} onChange={() => setBoard(!board)} />
          Message board with AdMon (starts the mock MAX API for this run)
        </label>
        {board && (
          <div className="grid-2">
            <label className="field">
              AdMon model
              {modelSelect(admonModel, setAdmonModel, options.admon_model)}
            </label>
            <label className="field">
              MAX API latency per request (ms)
              <input
                type="number"
                min={0}
                max={60000}
                step={500}
                value={latencyMs}
                onChange={(e) => setLatencyMs(Number(e.target.value))}
              />
            </label>
          </div>
        )}
        <div className="row">
          <button className="primary" disabled={starting || (source === "repo" && !repo.trim())} onClick={() => review.run(settings)}>
            Start
          </button>
        </div>
        {error && <Callout tone="bad" title="Could not start">{error}</Callout>}
      </div>
      <div className="stack side" style={{ gap: 14 }}>
        <Stat
          value={estimate === null ? "unknown" : `≈ ${money(estimate)}`}
          label={
            estimate === null
              ? `No measured runs with ${auditorResolved} yet`
              : `Estimated, from past audits with ${auditorResolved}${board ? ` (plus AdMon on ${admonResolved})` : ""}`
          }
        />
        {checks !== undefined ? (
          <Callout tone="warn" title="This run calls OpenAI with your key">
            <div className="stack" style={{ gap: 10 }}>
              <span>
                {estimate === null ? "The cost is not known yet for this model." : `About ${money(estimate)}.`} It runs{" "}
                {source === "case" ? caseId : repo} with {auditorResolved}
                {board ? ` and AdMon on ${admonResolved}` : ""}.
              </span>
              <Checklist checks={checks} />
              <div className="row">
                <ConfirmButton checks={checks} starting={starting} onClick={start} />
                <button className="ghost" onClick={review.cancel}>
                  Cancel
                </button>
              </div>
            </div>
          </Callout>
        ) : (
          <span className="small muted">
            Start runs the checks, then asks for confirmation. The server builds every command from these fields, and keys never reach
            this page.
          </span>
        )}
      </div>
    </div>
  );
}
