import { useEffect, useState } from "react";
import { api, type RunSummary } from "../api";
import { go } from "../App";
import { Loading, rewardTone, StatusPill } from "../components";
import { decimal, duration, money, percent, when } from "../format";

const REFRESH_MS = 4000;

export default function Runs() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>([]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .runs()
        .then((data) => alive && (setRuns(data), setError(null)))
        .catch((e: Error) => alive && setError(e.message));
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  if (!runs) return <Loading error={error} />;

  const toggle = (id: string) =>
    setPicked((current) => (current.includes(id) ? current.filter((x) => x !== id) : [...current, id].slice(-2)));
  const open = (run: RunSummary) => (run.kind === "e2e" ? go("run", run.id) : go("job", run.id));

  return (
    <div className="stack">
      <div className="row">
        <h2>Runs</h2>
        <span className="small muted">Panel runs (runs/) and Harbor jobs (jobs/), newest first</span>
        <span className="spacer" />
        <button disabled={picked.length !== 2} onClick={() => go("compare", picked[0], picked[1])}>
          Compare {picked.length}/2
        </button>
        <button className="primary" onClick={() => go("new")}>
          New run
        </button>
      </div>
      <table>
        <thead>
          <tr>
            <th style={{ width: 28 }} />
            <th>Started</th>
            <th>Kind</th>
            <th>Suite or case</th>
            <th>Models</th>
            <th>Status</th>
            <th className="num">Passed</th>
            <th className="num">Reward</th>
            <th className="num">Cost</th>
            <th className="num">Duration</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={`${run.kind}-${run.id}`} className="clickable" onClick={() => open(run)}>
              <td onClick={(e) => e.stopPropagation()}>
                {run.kind === "eval" && (
                  <input
                    type="checkbox"
                    style={{ width: "auto", height: "auto" }}
                    checked={picked.includes(run.id)}
                    onChange={() => toggle(run.id)}
                    title="Pick two eval runs to compare"
                  />
                )}
              </td>
              <td className="secondary">{when(run.started_at)}</td>
              <td className="secondary">{run.kind === "e2e" ? "End-to-end" : "Eval"}</td>
              <td>
                {run.title || <span className="muted">{run.id}</span>}
                {run.kind === "eval" && <div className="small faint mono">{run.id}</div>}
              </td>
              <td className="secondary">{run.models.join(" + ")}</td>
              <td>
                <StatusPill status={run.status} />
              </td>
              <td className="num">
                {run.kind === "e2e" && run.passed !== null ? (
                  <span className={run.passed ? "tone-good" : "tone-bad"}>{run.passed ? "yes" : "no"}</span>
                ) : (
                  percent(run.passed)
                )}
              </td>
              <td className={`num ${rewardTone(run.reward)}`}>{decimal(run.reward)}</td>
              <td className="num">{money(run.cost_usd)}</td>
              <td className="num secondary">
                {duration(run.duration_s)}
                {run.trials ? <div className="small faint">{run.trials} trials</div> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
