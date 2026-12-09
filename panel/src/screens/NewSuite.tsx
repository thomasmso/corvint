import { useEffect, useState } from "react";
import { api, type Options, type SuiteName, type SuiteSettings } from "../api";
import { go } from "../App";
import { Callout, Checklist, Loading, Stat } from "../components";
import { money, shortCase } from "../format";
import { AUDITOR_HINTS, ConfirmButton, DEFAULT, NewTabs, useChecks } from "./NewRun";

const SUITES: Record<SuiteName, string> = {
  "real-world": "Open-source games pinned to a commit, each with one defect or none",
  board: "The real-world games audited with the message board, against a mock MAX account",
  fixtures: "Generated iOS test apps",
  admon: "Questions and claims about the MAX account, answered by AdMon Agent",
};

export default function NewSuite() {
  const [options, setOptions] = useState<Options | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [suite, setSuite] = useState<SuiteName>("real-world");
  const [oracle, setOracle] = useState(false);
  const [auditor, setAuditor] = useState("platform");
  const [model, setModel] = useState(DEFAULT);
  const [allCases, setAllCases] = useState(true);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [concurrency, setConcurrency] = useState(4);
  const [attempts, setAttempts] = useState(1);
  const review = useChecks(api.suiteChecks);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    api.options().then(setOptions, (e: Error) => setError(e.message));
  }, []);

  if (!options) return <Loading error={error} />;

  const admon = suite === "admon";
  const cases = options.suites[suite] ?? [];
  const chosen = allCases ? cases : cases.filter((c) => picked.has(c));
  const fallback = admon ? options.admon_model : options.default_model;
  const resolved = model || fallback;
  const perTrial = oracle ? 0 : (admon ? options.cost_per_question : options.cost_per_audit)[resolved];
  const trials = chosen.length * attempts;
  const estimate = perTrial === undefined ? null : perTrial * trials;
  const settings: SuiteSettings = {
    suite,
    oracle,
    auditor,
    model: oracle ? null : model || null,
    case_ids: allCases ? [] : chosen,
    concurrency,
    attempts,
  };
  const checks = review.checksFor(settings);

  const pickSuite = (next: SuiteName) => {
    setSuite(next);
    setModel(DEFAULT);
    setPicked(new Set());
    setAllCases(true);
  };
  const toggle = (caseId: string) => {
    const next = new Set(picked);
    if (next.has(caseId)) next.delete(caseId);
    else next.add(caseId);
    setPicked(next);
  };
  const start = () => {
    setStarting(true);
    setError(null);
    api.startSuite(settings).then(
      (record) => go("job", record.id),
      (e: Error) => {
        setError(e.message);
        setStarting(false);
        review.cancel();
      },
    );
  };

  return (
    <div className="grid-detail">
      <div className="stack" style={{ gap: 16, maxWidth: 640 }}>
        <NewTabs current="suite" />
        <label className="field">
          Suite
          <select value={suite} onChange={(e) => pickSuite(e.target.value as SuiteName)}>
            {(Object.keys(SUITES) as SuiteName[]).map((s) => (
              <option key={s} value={s}>
                {s} ({options.suites[s]?.length ?? 0} cases)
              </option>
            ))}
          </select>
          <span className="muted">{SUITES[suite]}</span>
        </label>
        <div className="row">
          <label className="check">
            <input type="radio" checked={!oracle} onChange={() => setOracle(false)} /> {admon ? "AdMon Agent" : "Corvint"}
          </label>
          <label className="check">
            <input type="radio" checked={oracle} onChange={() => setOracle(true)} /> Oracle (the expected answers, no
            model calls: checks the verifier and the cases)
          </label>
        </div>
        {!oracle && (
          <div className="grid-2">
            <label className="field">
              {admon ? "AdMon Agent model" : "Auditor Agent model"}
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                <option value={DEFAULT}>Default ({fallback})</option>
                {options.models
                  .filter((m) => m !== fallback)
                  .map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
              </select>
            </label>
            {!admon && (
              <label className="field">
                Auditor mode
                <select value={auditor} onChange={(e) => setAuditor(e.target.value)}>
                  {options.auditors.map((a) => (
                    <option key={a}>{a}</option>
                  ))}
                </select>
                <span className="muted">{AUDITOR_HINTS[auditor]}</span>
              </label>
            )}
          </div>
        )}
        <div className="grid-2">
          <label className="field">
            Trials at once
            <input
              type="number"
              min={1}
              max={16}
              value={concurrency}
              onChange={(e) => setConcurrency(Number(e.target.value))}
            />
          </label>
          <label className="field">
            Attempts per case
            <input type="number" min={1} max={5} value={attempts} onChange={(e) => setAttempts(Number(e.target.value))} />
          </label>
        </div>
        <label className="check">
          <input type="checkbox" checked={allCases} onChange={() => setAllCases(!allCases)} />
          All {cases.length} cases
        </label>
        {!allCases && (
          <div className="stack small" style={{ gap: 4, maxHeight: 260, overflow: "auto" }}>
            {cases.map((c) => (
              <label key={c} className="check">
                <input type="checkbox" checked={picked.has(c)} onChange={() => toggle(c)} />
                <span className="mono">{shortCase(c)}</span>
              </label>
            ))}
          </div>
        )}
        <div className="row">
          <button className="primary" disabled={starting || chosen.length === 0} onClick={() => review.run(settings)}>
            Start
          </button>
          <span className="small muted">
            {trials} trial{trials === 1 ? "" : "s"}, each in its own Docker container
          </span>
        </div>
        {error && (
          <Callout tone="bad" title="Could not start">
            {error}
          </Callout>
        )}
      </div>
      <div className="stack side" style={{ gap: 14 }}>
        <Stat
          value={estimate === null ? "unknown" : oracle ? "free" : `≈ ${money(estimate)}`}
          label={
            oracle
              ? "The oracle makes no model calls"
              : estimate === null
                ? `No measured runs with ${resolved} yet`
                : `${trials} × ${money(perTrial ?? null)}, from past ${admon ? "questions" : "audits"} with ${resolved}`
          }
        />
        {checks !== undefined ? (
          <Callout tone={oracle ? undefined : "warn"} title={oracle ? "Start the oracle run" : "This suite calls OpenAI with your key"}>
            <div className="stack" style={{ gap: 10 }}>
              <span>
                {oracle
                  ? "No model calls."
                  : estimate === null
                    ? "The cost is not known yet for this model."
                    : `About ${money(estimate)}.`}{" "}
                {trials} trial{trials === 1 ? "" : "s"} of {suite}
                {oracle ? " with the oracle" : ` with ${resolved}`}, {concurrency} at a time.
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
            The panel exports the tasks, then runs Harbor; results go to jobs/ like any Harbor job, and the job's page
            fills in as trials finish.
          </span>
        )}
      </div>
    </div>
  );
}
