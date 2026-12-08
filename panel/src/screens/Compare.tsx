import { useEffect, useState } from "react";
import { api, type JobDetail } from "../api";
import { go } from "../App";
import { counted, Loading, rewardTone, Stat } from "../components";
import { decimal, duration, money, percent, shortCase } from "../format";
import { byCase, type CaseResult } from "../jobs";

export default function Compare({ a, b }: { a: string; b: string }) {
  const [jobs, setJobs] = useState<[JobDetail, JobDetail] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.job(a), api.job(b)]).then(([x, y]) => setJobs([x, y]), (e: Error) => setError(e.message));
  }, [a, b]);

  if (!jobs) return <Loading error={error} />;
  const [left, right] = jobs;
  const leftCases = new Map(byCase(left.trials).map((c) => [c.caseId, c]));
  const rightCases = new Map(byCase(right.trials).map((c) => [c.caseId, c]));
  const caseIds = [...new Set([...leftCases.keys(), ...rightCases.keys()])];
  const rows = caseIds
    .map((id) => ({ id, l: leftCases.get(id), r: rightCases.get(id) }))
    .sort((x, y) => Math.abs(diff(y.l, y.r)) - Math.abs(diff(x.l, x.r)));
  const label = (job: JobDetail) => `${job.summary.models.join(", ")}${job.auditor ? ` (${job.auditor})` : ""}`;
  const perAudit = (job: JobDetail) =>
    job.summary.cost_usd !== null && job.summary.trials ? job.summary.cost_usd / job.summary.trials : null;
  const ratio = perAudit(left) && perAudit(right) ? perAudit(right)! / perAudit(left)! : null;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="row">
        <h2>
          {label(left)} vs {label(right)}
        </h2>
        <span className="small muted">{left.suite === right.suite ? left.suite : `${left.suite} / ${right.suite}`}</span>
      </div>
      <div className="grid-2">
        {[left, right].map((job, i) => (
          <div className="card" key={job.summary.id}>
            <div className="card-header">
              <span className="legend">
                <span className="swatch" style={{ background: i === 0 ? "var(--text-3)" : "var(--accent)" }} />
                {label(job)}
              </span>
              <span className="spacer" />
              <a href={`#/job/${encodeURIComponent(job.summary.id)}`} className="mono small">
                {job.summary.id}
              </a>
            </div>
            <div className="card-body stats">
              <Stat value={percent(job.summary.passed)} label="Passed" />
              <Stat value={decimal(job.summary.reward)} label="Reward" />
              <Stat value={byCase(job.trials).reduce((n, c) => n + c.missed.length, 0)} label="Rules missed" />
              <Stat value={money(job.summary.cost_usd)} label="Cost" />
              <Stat value={duration(job.summary.duration_s)} label="Duration" />
            </div>
          </div>
        ))}
      </div>
      {ratio && (
        <p className="secondary">
          Per audit: {label(left)} {money(perAudit(left))}, {label(right)} {money(perAudit(right))} ({ratio.toFixed(1)}×).
        </p>
      )}
      <table>
        <thead>
          <tr>
            <th>Case (biggest difference first)</th>
            <th>Mean reward</th>
            <th className="num">{label(left)}</th>
            <th className="num">{label(right)}</th>
            <th className="num">Difference</th>
            <th>Missed: {left.summary.models[0]}</th>
            <th>Missed: {right.summary.models[0]}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, l, r }) => (
            <tr key={id}>
              <td>{shortCase(id)}</td>
              <td>
                <div className="bars">
                  <div className="bar a" style={{ width: `${(l?.reward ?? 0) * 100}%` }} />
                  <div className="bar b" style={{ width: `${(r?.reward ?? 0) * 100}%` }} />
                </div>
              </td>
              <td className={`num ${rewardTone(l?.reward ?? null)}`}>{decimal(l?.reward)}</td>
              <td className={`num ${rewardTone(r?.reward ?? null)}`}>{decimal(r?.reward)}</td>
              <td className="num">{l && r ? signed(diff(l, r)) : "—"}</td>
              <td className="small secondary">{l ? counted(l.missed) || "none" : "—"}</td>
              <td className="small secondary">{r ? counted(r.missed) || "none" : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div>
        <button className="ghost" onClick={() => go()}>
          ← Back to runs
        </button>
      </div>
    </div>
  );
}

function diff(l: CaseResult | undefined, r: CaseResult | undefined): number {
  return (r?.reward ?? 0) - (l?.reward ?? 0);
}

function signed(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}`;
}
