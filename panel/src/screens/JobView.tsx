import { Fragment, useEffect, useState } from "react";
import { api, type JobDetail } from "../api";
import { Callout, counted, Loading, rewardTone, Stat, StatusPill } from "../components";
import { decimal, duration, money, percent, shortCase, when } from "../format";
import { byCase } from "../jobs";

const POLL_MS = 3000;

export default function JobView({ name }: { name: string }) {
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const running = job?.summary.status === "running";
  useEffect(() => {
    const load = () => api.job(name).then(setJob, (e: Error) => setError(e.message));
    load();
    if (!running) return;
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [name, running]);

  if (!job) return <Loading error={error} />;
  const { summary, launch } = job;
  const total = summary.trials;
  const cases = byCase(job.trials).sort((a, b) => (a.reward ?? 0) - (b.reward ?? 0));
  const missed = cases.reduce((n, c) => n + c.missed.length, 0);
  const extra = cases.flatMap((c) => c.falsePositives);
  const errors = cases.reduce((n, c) => n + c.errors, 0);
  const auditorSuite = job.suite === "real-world" || job.suite === "fixtures";

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="row">
        <h2>
          {summary.title || job.suite} · {summary.models.join(", ")}
        </h2>
        <StatusPill status={summary.status} />
        <span className="spacer" />
        {launch && running && (
          <button className="danger" onClick={() => api.stop(name).catch((e: Error) => setError(e.message))}>
            Stop
          </button>
        )}
        <span className="small muted mono">jobs/{name}</span>
      </div>
      {error && <p className="tone-bad">{error}</p>}
      {launch && running && (
        <div className="small muted row">
          <span className="dot pulse" style={{ color: "var(--accent)" }} />
          {launch.step}… {job.trials.length}
          {total ? ` of ${total}` : ""} trials done
        </div>
      )}
      {launch?.status === "error" && <Callout tone="bad" title="The suite failed">{launch.error}</Callout>}
      {launch?.status === "stopped" && (
        <Callout tone="warn" title="Stopped">
          Trials that finished before the stop are below.
        </Callout>
      )}
      <div className="stats">
        <Stat value={percent(summary.passed)} label="Trials passed" />
        <Stat value={decimal(summary.reward)} label="Mean reward" />
        {auditorSuite && <Stat value={missed} label="Rules missed" tone={missed ? "bad" : "good"} />}
        {auditorSuite && <Stat value={extra.length} label="False positives" tone={extra.length ? "bad" : "good"} />}
        {errors > 0 && <Stat value={errors} label="Errored trials" tone="bad" />}
        <Stat value={money(summary.cost_usd)} label="Cost" />
        <Stat value={duration(summary.duration_s)} label={`Duration (${summary.trials ?? "?"} trials)`} />
        <Stat value={when(summary.started_at)} label="Started" />
      </div>
      {auditorSuite && extra.length > 0 && (
        <Callout title="Where the reward went">
          {missed === 0 ? "No expected finding was missed. " : `${missed} expected findings were missed. `}
          False positives by rule: {counted(extra)}.
        </Callout>
      )}
      <table>
        <thead>
          <tr>
            <th>Case</th>
            <th className="num">Trials</th>
            <th className="num">Passed</th>
            <th className="num">Mean reward</th>
            <th>{auditorSuite ? "Missed" : "Missing"}</th>
            {auditorSuite && <th>False positives</th>}
            <th className="num">Cost</th>
          </tr>
        </thead>
        <tbody>
          {cases.map((c) => (
            <Fragment key={c.caseId}>
              <tr className="clickable" onClick={() => setOpen(open === c.caseId ? null : c.caseId)}>
                <td>
                  <span className="faint">{open === c.caseId ? "▾ " : "▸ "}</span>
                  {shortCase(c.caseId)}
                </td>
                <td className="num">{c.trials.length}</td>
                <td className="num">{c.passed}</td>
                <td className={`num ${rewardTone(c.reward)}`}>{decimal(c.reward)}</td>
                <td className="small secondary">{counted(c.missed) || <span className="faint">none</span>}</td>
                {auditorSuite && (
                  <td className="small secondary">{counted(c.falsePositives) || <span className="faint">none</span>}</td>
                )}
                <td className="num">{money(c.cost)}</td>
              </tr>
              {open === c.caseId &&
                c.trials.map((trial) => (
                  <tr key={trial.trial} className="sub">
                    <td className="mono faint">{trial.trial}</td>
                    <td className="num">{duration(trial.duration_s)}</td>
                    <td className="num">{trial.passed ? "yes" : "no"}</td>
                    <td className={`num ${rewardTone(trial.reward)}`}>{decimal(trial.reward)}</td>
                    <td className="secondary">
                      {trial.error && <div className="tone-bad">{trial.error}</div>}
                      {trial.missed.map((m) => (
                        <div key={m}>{m}</div>
                      ))}
                    </td>
                    {auditorSuite && (
                      <td className="secondary">
                        {trial.false_positives.map((f, i) => (
                          <div key={i}>{f}</div>
                        ))}
                      </td>
                    )}
                    <td className="num">{money(trial.cost_usd)}</td>
                  </tr>
                ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
