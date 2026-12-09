import { useEffect, useMemo, useState } from "react";
import { api, type AppDetail, type AuditReport, type FixReport, type BoardMessage, type Member, type RunRecord } from "../api";
import { Callout, Loading, Stat, StatusPill } from "../components";
import { duration, money, seconds } from "../format";

const MAX_LOG_LINES = 400;
const NAMES: Record<Member, string> = { auditor: "Auditor Agent", admon: "AdMon Agent", user: "You" };

type Block =
  | { type: "work"; sender: Member; notes: BoardMessage[] }
  | { type: "message"; message: BoardMessage };

/**
 * The board as a thread: each message, and between two messages one folded block of notes per
 * member (members work at the same time, so their notes interleave on the board).
 */
function toBlocks(messages: BoardMessage[]): Block[] {
  const blocks: Block[] = [];
  let pending = new Map<Member, BoardMessage[]>();
  const flush = () => {
    const groups = [...pending.entries()].sort((a, b) => a[1][0].timestamp.localeCompare(b[1][0].timestamp));
    for (const [sender, notes] of groups) blocks.push({ type: "work", sender, notes });
    pending = new Map();
  };
  for (const message of messages) {
    if (message.kind === "note") {
      pending.set(message.sender, [...(pending.get(message.sender) ?? []), message]);
    } else {
      flush();
      blocks.push({ type: "message", message });
    }
  }
  flush();
  return blocks;
}

export default function RunView({ runId }: { runId: string }) {
  const [record, setRecord] = useState<RunRecord | null>(null);
  const [messages, setMessages] = useState<BoardMessage[]>([]);
  const [statuses, setStatuses] = useState<Map<string, BoardMessage>>(new Map());
  const [logs, setLogs] = useState<string[]>([]);
  const [report, setReport] = useState<AuditReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date().toISOString());

  useEffect(() => {
    const source = api.events(runId);
    // A reconnect replays the run from the start
    source.addEventListener("open", () => {
      setMessages([]);
      setStatuses(new Map());
      setLogs([]);
    });
    source.addEventListener("message", (e) => {
      const message: BoardMessage = JSON.parse(e.data);
      // A status is not a reply: it shows on the question's pending bubble
      if (message.kind === "status" && message.reply_to) {
        setStatuses((s) => new Map(s).set(message.reply_to!, message));
      } else {
        setMessages((m) => [...m, message]);
      }
    });
    source.addEventListener("log", (e) => setLogs((l) => [...l.slice(1 - MAX_LOG_LINES), JSON.parse(e.data)]));
    source.addEventListener("status", (e) => setRecord(JSON.parse(e.data)));
    source.addEventListener("end", () => {
      source.close();
      api.run(runId).then((detail) => setReport(detail.report), (e: Error) => setError(e.message));
    });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) setError("Lost the connection to the panel.");
    };
    return () => source.close();
  }, [runId]);

  const running = record?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(new Date().toISOString()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  const blocks = useMemo(() => toBlocks(messages), [messages]);
  if (!record) return <Loading error={error} />;

  const start = record.started_at;
  const end = record.finished_at ?? now;
  const admonNotes = messages.filter((m) => m.sender === "admon" && m.kind === "note" && m.waited_ms !== null);
  const waited = admonNotes.reduce((sum, m) => sum + (m.waited_ms ?? 0), 0);
  const replies = new Map(messages.filter((m) => m.reply_to).map((m) => [m.reply_to!, m]));
  const said = messages.filter((m) => m.kind !== "note");
  const title = record.settings.case_id ?? record.settings.repo ?? record.id;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="row">
        <h2>{title}</h2>
        <StatusPill status={record.status} />
        {record.settings.board && <span className="pill">board on</span>}
        <span className="spacer" />
        {running && (
          <button className="danger" onClick={() => api.stop(runId).catch((e: Error) => setError(e.message))}>
            Stop
          </button>
        )}
      </div>
      <Outcome record={record} />
      {error && <p className="tone-bad">{error}</p>}
      {!running && record.settings.case_id && (
        <AppRun runId={runId} canFix={record.status === "finished" && (record.findings ?? 0) > 0} />
      )}
      <div className="grid-detail">
        <div className="stack" style={{ gap: 14 }}>
          {record.settings.board && <Timeline messages={messages} start={start} end={end} />}
          <div className="thread">
            {blocks.map((block, i) =>
              block.type === "work" ? (
                <Work
                  key={`w${block.notes[0].id}`}
                  sender={block.sender}
                  notes={block.notes}
                  start={start}
                  open={running && i === blocks.length - 1}
                />
              ) : (
                <Handoff key={block.message.id} message={block.message} start={start} />
              ),
            )}
            {running && (
              <div className="small muted row">
                <span className="dot pulse" style={{ color: "var(--accent)" }} />
                {record.step}… {Math.round(seconds(start, now))} s
              </div>
            )}
            {!running && record.finished_at && (
              <div className="small muted">
                +{Math.round(seconds(start, record.finished_at))} s · run {record.status}
                {record.findings !== null && ` with ${record.findings} finding${record.findings === 1 ? "" : "s"}`}
              </div>
            )}
            {!record.settings.board && messages.length === 0 && (
              <p className="muted">No message board in this run; the auditor's log is on the right.</p>
            )}
          </div>
          {record.settings.board && (
            <div className="card">
              <div className="card-header">
                <span className="strong">Agent conversation</span>
                <span className="muted">
                  {said.length} message{said.length === 1 ? "" : "s"} between the Auditor Agent and AdMon Agent
                </span>
              </div>
              <div className="card-body thread">
                {said.map((message) => (
                  <Bubble
                    key={message.id}
                    message={message}
                    start={start}
                    reply={replies.get(message.id)}
                    messages={messages}
                  />
                ))}
                {messages
                  .filter((m) => (m.kind === "question" || m.kind === "claim") && !replies.has(m.id))
                  .map((m) => (
                    <Pending key={`p${m.id}`} message={m} status={statuses.get(m.id)} start={start} running={running} />
                  ))}
                {said.length === 0 && (
                  <p className="small muted">
                    {running ? "No messages yet." : "The auditor did not post anything to AdMon in this run."}
                  </p>
                )}
              </div>
            </div>
          )}
        </div>
        <div className="stack side" style={{ gap: 16 }}>
          <div className="stats">
            <Stat value={duration(seconds(start, end))} label="Duration" />
            <Stat value={money(record.cost_usd)} label="Cost" />
            <Stat value={record.findings ?? "—"} label="Findings" />
            {record.settings.board && (
              <Stat
                value={admonNotes.length}
                label={`MAX API calls${waited ? `, ${(waited / 1000).toFixed(1)} s waiting` : ""}`}
                tone={admonNotes.length === 0 && !running ? "warn" : undefined}
              />
            )}
          </div>
          {report?.findings.map((finding, i) => (
            <div className="card" key={i}>
              <div className="card-header">
                <span className="mono">{finding.rule_id}</span>
                <span className="spacer" />
                <span className="muted">{finding.severity}</span>
              </div>
              <div className="card-body stack" style={{ gap: 6 }}>
                <div className="strong">{finding.title}</div>
                {finding.evidence.map((evidence, j) => (
                  <div key={j} className="small secondary">
                    <span className="mono">
                      {evidence.file_path}
                      {evidence.line_start ? `:${evidence.line_start}` : ""}
                      {evidence.line_end && evidence.line_end !== evidence.line_start ? `-${evidence.line_end}` : ""}
                    </span>{" "}
                    {evidence.description}
                  </div>
                ))}
              </div>
            </div>
          ))}
          {report && <div className="small secondary">{report.summary}</div>}
          <Settings record={record} />
          <Log lines={logs} />
        </div>
      </div>
    </div>
  );
}

function Outcome({ record }: { record: RunRecord }) {
  if (record.status === "running") return null;
  if (record.status === "error") return <Callout tone="bad" title="The run failed">{record.error}</Callout>;
  if (record.status === "stopped") return <Callout tone="warn" title="Stopped" />;
  const score = record.score;
  if (!score) return <Callout title={`Finished with ${record.findings ?? 0} findings`}>Not a scored case.</Callout>;
  if (score.fp === 0 && score.fn === 0) {
    const title =
      score.tp === 0
        ? "Passed: reported clean, as expected"
        : `Passed: found all ${score.tp} expected findings, no false positives`;
    return <Callout tone="good" title={title} />;
  }
  return (
    <Callout tone="bad" title={`Failed: ${score.fn} missed, ${score.fp} false positive${score.fp === 1 ? "" : "s"}`}>
      {score.missed.map((m) => (
        <div key={m}>
          Missed <span className="mono">{m}</span>
        </div>
      ))}
      {score.false_positives.map((f) => (
        <div key={f}>
          Not expected: <span className="mono">{f}</span>
        </div>
      ))}
    </Callout>
  );
}

const APP_OUTCOMES: Record<string, { tone: "good" | "warn" | "bad"; title: string }> = {
  shown: { tone: "good", title: "The interstitial showed" },
  not_shown: { tone: "warn", title: "No interstitial on screen in time" },
  error: { tone: "bad", title: "Running the app failed" },
  stopped: { tone: "warn", title: "Stopped" },
};

/**
 * Build the run's case and run it on the Android emulator until its interstitial shows; with the
 * fix, the integration agent first fixes the run's findings in the build's copy of the code.
 */
function AppRun({ runId, canFix }: { runId: string; canFix: boolean }) {
  const [app, setApp] = useState<AppDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const running = app?.record?.status === "running";

  useEffect(() => {
    let live = true;
    const load = () =>
      api.app(runId).then(
        (detail) => live && setApp(detail),
        (e: Error) => live && setError(e.message),
      );
    load();
    if (!running) return () => void (live = false);
    const timer = window.setInterval(load, 1000);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [runId, running]);

  if (!app) return null;
  const record = app.record;
  if (app.problem && !record) return null;
  const outcome = record && !running ? APP_OUTCOMES[record.status] : null;
  const start = (fix: boolean) => {
    setError(null);
    api.startApp(runId, fix).then(
      () => api.app(runId).then(setApp),
      (e: Error) => setError(e.message),
    );
  };

  return (
    <div className="card">
      <div className="card-header">
        <span className="strong">The app on the Android emulator</span>
        <span className="spacer" />
        {running ? (
          <button className="danger" onClick={() => api.stopApp(runId).catch((e: Error) => setError(e.message))}>
            Stop
          </button>
        ) : (
          <>
            <button onClick={() => start(false)} disabled={app.problem !== null}>
              {record && !record.fix ? "Run the app again" : "Run the app"}
            </button>
            {canFix && (
              <button className="primary" onClick={() => start(true)} disabled={app.problem !== null}>
                Fix with the integration agent and run
              </button>
            )}
          </>
        )}
      </div>
      <div className="card-body stack" style={{ gap: 10 }}>
        {!record && (
          <p className="small muted">
            Builds this case, starts it on the emulator (booting it if needed) and waits for the interstitial. With
            the fix, the integration agent first fixes this run's findings in the build's copy of the code. The first
            launch shows AppLovin's privacy prompt: tap Continue in the emulator window.
          </p>
        )}
        {running && record && (
          <div className="small muted row">
            <span className="dot pulse" style={{ color: "var(--accent)" }} />
            {app.step ?? "Starting"}… {Math.round(seconds(record.started_at, new Date().toISOString()))} s
          </div>
        )}
        {outcome && (
          <Callout tone={outcome.tone} title={outcome.title}>
            {record?.error}
          </Callout>
        )}
        {error && <p className="tone-bad">{error}</p>}
        {record?.fix && app.fix && <FixResult fix={app.fix} diff={app.diff} />}
        {app.screen && !running && record && (
          <img
            src={api.screen(runId, record.finished_at ?? record.started_at)}
            alt="The emulator's screen when the app run ended"
            style={{ maxHeight: 520, alignSelf: "flex-start", borderRadius: "var(--radius)", border: "1px solid var(--stroke)" }}
          />
        )}
        {app.log.length > 0 && (
          <div className="stack" style={{ gap: 6 }}>
            <button className="work-toggle" onClick={() => setOpen(!open)}>
              <span>{open ? "▾" : "▸"}</span>
              <span>Build and device log · {app.log.length} lines</span>
            </button>
            {open && <div className="log">{app.log.join("\n")}</div>}
          </div>
        )}
      </div>
    </div>
  );
}

function FixResult({ fix, diff }: { fix: FixReport; diff: string | null }) {
  const [open, setOpen] = useState(true);
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="strong">The integration agent's changes</div>
      {fix.fixed.map((f) => (
        <div key={f.rule_id + f.change} className="small">
          <span className="mono">{f.rule_id}</span> {f.change}
        </div>
      ))}
      {fix.not_fixed.map((n) => (
        <div key={n} className="small muted">
          Not fixed: {n}
        </div>
      ))}
      <div className="small secondary">{fix.summary}</div>
      {diff && (
        <>
          <button className="work-toggle" onClick={() => setOpen(!open)}>
            <span>{open ? "▾" : "▸"}</span>
            <span>Diff · {diff.split("\n").filter((l) => /^[+-][^+-]/.test(l)).length} lines changed</span>
          </button>
          {open && <div className="log">{diff}</div>}
        </>
      )}
    </div>
  );
}

function Bubble({
  message,
  start,
  reply,
  messages,
}: {
  message: BoardMessage;
  start: string;
  reply: BoardMessage | undefined;
  messages: BoardMessage[];
}) {
  const right = message.sender === "admon";
  const verdict = message.kind === "verdict" ? message.body.split(":")[0] : null;
  const asked = message.kind === "question" || message.kind === "claim";
  let footer: string | null = null;
  if (asked && reply) {
    footer = `${NAMES[reply.sender]} replied in ${Math.round(seconds(message.timestamp, reply.timestamp))} s`;
  } else if (message.reply_to) {
    const asking = messages.find((m) => m.id === message.reply_to);
    const lookups = messages.filter(
      (m) =>
        m.sender === message.sender &&
        m.kind === "note" &&
        m.waited_ms !== null &&
        asking &&
        m.timestamp >= asking.timestamp &&
        m.timestamp <= message.timestamp,
    );
    const waited = lookups.reduce((sum, m) => sum + (m.waited_ms ?? 0), 0);
    footer = `Reply to ${message.reply_to} · ${lookups.length} MAX API call${lookups.length === 1 ? "" : "s"}`;
    if (waited) footer += `, ${(waited / 1000).toFixed(1)} s waiting`;
  }
  return (
    <>
      <div id={bubbleId(message)} className={`bubble-row ${right ? "right" : ""}`}>
        <div className="bubble-wrap">
          <div className="row small">
            <span className="strong">{NAMES[message.sender]}</span>
            <span className="muted">
              to {message.recipient === "all" ? "everyone" : NAMES[message.recipient]} · {message.kind} · {message.id} · +
              {Math.round(seconds(start, message.timestamp))} s
            </span>
          </div>
          <div className={`bubble ${message.sender} ${verdict ? `verdict-${verdict}` : ""}`}>{message.body}</div>
          {message.refs.length > 0 && (
            <div className="refs">
              {message.refs.map((ref, i) => (
                <span key={i} className="pill mono" title={ref.detail ?? undefined}>
                  {ref.type}: {ref.value}
                </span>
              ))}
            </div>
          )}
          {footer && <div className="small muted">{footer}</div>}
        </div>
      </div>
    </>
  );
}

const bubbleId = (message: BoardMessage) => `message-${message.id}`;

/** Where a message went in the trajectory; the message itself is in the conversation below. */
function Handoff({ message, start }: { message: BoardMessage; start: string }) {
  const to = message.recipient === "all" ? "everyone" : NAMES[message.recipient];
  const jump = () => document.getElementById(bubbleId(message))?.scrollIntoView({ behavior: "smooth", block: "center" });
  return (
    <button className={`handoff ${message.sender}`} onClick={jump}>
      <span className="faint">+{Math.round(seconds(start, message.timestamp))} s</span>
      <span>
        {NAMES[message.sender]} → {to}: {message.kind} {message.id}
      </span>
      <span className="faint">↓</span>
    </button>
  );
}

/** Where the reply to `message` will go: after everything posted since, at the end of the thread. */
function Pending({
  message,
  status,
  start,
  running,
}: {
  message: BoardMessage;
  status: BoardMessage | undefined;
  start: string;
  running: boolean;
}) {
  const who = NAMES[(status?.sender ?? message.recipient) as Member] ?? "Someone";
  return (
    <div className={`bubble-row ${message.sender === "admon" ? "" : "right"}`}>
      <div className="bubble-wrap">
        <div className="bubble pending">
          {running ? (
            <>
              <span className="dot pulse" /> {who} is working on {message.id}…
            </>
          ) : status ? (
            `No reply to ${message.id}: the audit ended while ${who} was still working on it.`
          ) : (
            `No reply to ${message.id}: the audit ended before ${who} answered.`
          )}
        </div>
        {status && (
          <div className="small muted">
            {who} at +{Math.round(seconds(start, status.timestamp))} s: {status.body}
          </div>
        )}
      </div>
    </div>
  );
}

function Work({ sender, notes, start, open }: { sender: Member; notes: BoardMessage[]; start: string; open: boolean }) {
  const [expanded, setExpanded] = useState<boolean | null>(null);
  const shown = expanded ?? open;
  const first = notes[0].timestamp;
  const last = notes[notes.length - 1].timestamp;
  const failed = notes.filter((n) => n.body.includes(": error:")).length;
  const waits = notes.filter((n) => sender === "admon" && (n.waited_ms ?? 0) >= 1000);
  const span = Math.max(1, Math.round(seconds(first, last) + (notes[0].waited_ms ?? 0) / 1000));
  return (
    <div className={`work ${sender}`}>
      <button className="work-toggle" onClick={() => setExpanded(!shown)}>
        <span>{shown ? "▾" : "▸"}</span>
        <span>
          {NAMES[sender]} worked {span} s · {notes.length} step{notes.length === 1 ? "" : "s"}
        </span>
        {failed > 0 && <span className="tone-bad small">{failed} failed</span>}
        {waits.length > 0 && <span className="wait">MAX API {waitsLabel(waits)}</span>}
      </button>
      {shown && (
        <div className="work-steps">
          {notes.map((note) => {
            const isWait = sender === "admon" && (note.waited_ms ?? 0) >= 1000;
            return (
              <div key={note.id} className={`step ${note.body.includes(": error:") ? "failed" : ""}`}>
                <span className="faint">+{Math.round(seconds(start, note.timestamp))} s</span>
                <span>{note.body}</span>
                {note.waited_ms !== null &&
                  (isWait ? (
                    <span className="wait">waited {(note.waited_ms / 1000).toFixed(1)} s</span>
                  ) : (
                    <span className="faint">{note.waited_ms} ms</span>
                  ))}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** "2 × 5.0 s" or "5.0 s, 7.2 s": lookups can run in parallel, so waits are not summed. */
function waitsLabel(notes: BoardMessage[]): string {
  const waits = notes.map((n) => ((n.waited_ms ?? 0) / 1000).toFixed(1));
  return new Set(waits).size === 1 && waits.length > 1 ? `${waits.length} × ${waits[0]} s` : waits.map((w) => `${w} s`).join(", ");
}

function Timeline({ messages, start, end }: { messages: BoardMessage[]; start: string; end: string }) {
  const total = Math.max(5, seconds(start, end));
  const width = 720;
  const left = 92;
  const x = (iso: string) => left + (Math.max(0, seconds(start, iso)) / total) * (width - left - 10);
  const lanes: Record<Member, number> = { auditor: 18, admon: 50, user: 82 };
  const asked = messages.filter((m) => m.kind === "question" || m.kind === "claim");
  const replyTo = new Map(messages.filter((m) => m.reply_to).map((m) => [m.reply_to!, m]));
  const ticks = Array.from({ length: 5 }, (_, i) => (total * i) / 4);
  return (
    <svg viewBox={`0 0 ${width} 82`} width="100%" style={{ display: "block" }}>
      {(["auditor", "admon"] as Member[]).map((member) => (
        <g key={member}>
          <text x={0} y={lanes[member] + 4} fontSize={11} fill="var(--text-3)">
            {NAMES[member]}
          </text>
          <line x1={left} x2={width - 10} y1={lanes[member]} y2={lanes[member]} stroke="var(--stroke)" />
        </g>
      ))}
      {asked.map((question) => {
        const reply = replyTo.get(question.id);
        const from = x(question.timestamp);
        const to = reply ? x(reply.timestamp) : x(end);
        return (
          <rect
            key={`busy-${question.id}`}
            x={from}
            y={lanes.admon - 6}
            width={Math.max(2, to - from)}
            height={12}
            rx={2}
            fill="var(--fill)"
          />
        );
      })}
      {messages
        .filter((m) => m.kind === "note")
        .map((note) => {
          const y = lanes[note.sender];
          const waitedS = (note.waited_ms ?? 0) / 1000;
          if (note.sender === "admon" && waitedS >= 1) {
            const to = x(note.timestamp);
            const from = Math.max(left, to - (waitedS / total) * (width - left - 10));
            return <rect key={note.id} x={from} y={y - 4} width={to - from} height={8} rx={2} fill="var(--warn)" opacity={0.75} />;
          }
          return <circle key={note.id} cx={x(note.timestamp)} cy={y} r={2.5} fill="var(--text-3)" />;
        })}
      {asked.map((question) => {
        const reply = replyTo.get(question.id);
        return (
          <g key={`link-${question.id}`}>
            <line
              x1={x(question.timestamp)}
              x2={x(question.timestamp)}
              y1={lanes[question.sender]}
              y2={lanes.admon}
              stroke="var(--accent)"
              strokeDasharray="3 2"
            />
            {reply && (
              <line
                x1={x(reply.timestamp)}
                x2={x(reply.timestamp)}
                y1={lanes[reply.sender]}
                y2={lanes[question.sender]}
                stroke="var(--accent)"
                strokeDasharray="3 2"
              />
            )}
          </g>
        );
      })}
      {messages
        .filter((m) => m.kind !== "note")
        .map((m) => (
          <circle key={m.id} cx={x(m.timestamp)} cy={lanes[m.sender]} r={4.5} fill="var(--accent)" />
        ))}
      {ticks.map((t) => (
        <text key={t} x={left + (t / total) * (width - left - 10)} y={78} fontSize={10} fill="var(--text-4)" textAnchor="middle">
          {Math.round(t)} s
        </text>
      ))}
    </svg>
  );
}

function Settings({ record }: { record: RunRecord }) {
  const s = record.settings;
  return (
    <div className="stack small secondary" style={{ gap: 3 }}>
      <div className="strong" style={{ color: "var(--text)" }}>
        Settings
      </div>
      <div>
        Auditor Agent: {s.auditor}, {s.auditor_model ?? "default model"}
      </div>
      {s.board ? (
        <>
          <div>AdMon Agent: {s.admon_model ?? "default model"}</div>
          <div>MAX API: mock, {s.latency_ms / 1000} s per request, key made for this run</div>
        </>
      ) : (
        <div>No message board</div>
      )}
      {Object.entries(record.usage).map(([model, usage]) => (
        <div key={model}>
          {model}: {usage.turns} turns, {usage.input_tokens.toLocaleString()} in ({usage.cached_tokens.toLocaleString()}{" "}
          cached) / {usage.output_tokens.toLocaleString()} out
        </div>
      ))}
      <div className="mono faint">runs/{record.id}/</div>
    </div>
  );
}

function Log({ lines }: { lines: string[] }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const shown = all ? lines : lines.filter((line) => !line.includes("HTTP Request:"));
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="row">
        <button className="work-toggle" onClick={() => setOpen(!open)}>
          <span>{open ? "▾" : "▸"}</span>
          <span>Auditor Agent log · {shown.length} lines</span>
        </button>
        <span className="spacer" />
        {open && (
          <label className="check small muted">
            <input type="checkbox" checked={all} onChange={() => setAll(!all)} /> HTTP requests
          </label>
        )}
      </div>
      {open && <div className="log">{shown.join("\n")}</div>}
    </div>
  );
}
