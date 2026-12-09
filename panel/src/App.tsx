import { useEffect, useState } from "react";
import Compare from "./screens/Compare";
import JobView from "./screens/JobView";
import NewRun from "./screens/NewRun";
import NewSuite from "./screens/NewSuite";
import RunView from "./screens/RunView";
import Runs from "./screens/Runs";

/** Routes live in the hash (#/run/<id>), so the server only ever serves index.html. */
function useRoute(): string[] {
  const read = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const update = () => setRoute(read());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function go(...parts: string[]) {
  window.location.hash = "/" + parts.map(encodeURIComponent).join("/");
}

export default function App() {
  const route = useRoute();
  const [screen, a, b] = route;
  let page;
  switch (screen) {
    case "run":
      page = <RunView key={a} runId={a} />;
      break;
    case "job":
      page = <JobView key={a} name={a} />;
      break;
    case "compare":
      page = <Compare key={`${a}/${b}`} a={a} b={b} />;
      break;
    case "new":
      page = a === "suite" ? <NewSuite /> : <NewRun />;
      break;
    default:
      page = <Runs />;
  }
  const tab = screen === "new" ? "new" : "runs";
  return (
    <div className="app">
      <div className="topbar">
        <h1>Corvint control panel</h1>
        <nav className="nav">
          <a href="#/" className={tab === "runs" ? "active" : ""}>
            Runs
          </a>
          <a href="#/new" className={tab === "new" ? "active" : ""}>
            New run
          </a>
        </nav>
        <span className="spacer" />
        <span className="small faint">local only · 127.0.0.1</span>
      </div>
      {page}
    </div>
  );
}
