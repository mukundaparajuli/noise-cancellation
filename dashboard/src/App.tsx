import { useEffect, useState } from "react";
import { api, Status } from "./api";
import { useLive } from "./live";
import Overview from "./pages/Overview";
import LivePage from "./pages/Live";
import Calibration from "./pages/Calibration";
import Experiments from "./pages/Experiments";
import Settings from "./pages/Settings";

const TABS = [
  "Overview",
  "Live",
  "Calibration",
  "Experiments",
  "Settings",
] as const;

export default function App() {
  const { live, connected } = useLive();
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview");
  const [fallback, setFallback] = useState<Status | null>(null);
  useEffect(() => {
    if (!connected)
      api
        .get<Status>("/api/status")
        .then(setFallback)
        .catch(() => setFallback({ connected: false, mode: "DISCONNECTED" }));
  }, [connected]);
  const s: Status = live?.status ??
    fallback ?? { connected: false, mode: "DISCONNECTED" };
  const mode = !connected && !live ? "DISCONNECTED" : s.mode;
  return (
    <div className="app">
      <div className={`banner ${mode}`}>
        {mode === "SIMULATION" && (
          <>
            SIMULATION — simulated duct, not hardware
            <small>no value on this screen is a physical measurement</small>
          </>
        )}
        {mode === "HARDWARE" && <>HARDWARE — live audio device</>}
        {mode === "DISCONNECTED" && (
          <>{s.error ?? "Control service or engine not reachable"}</>
        )}
      </div>
      <header className="top">
        <h1>ANC Research Console</h1>
        <nav>
          {TABS.map((t) => (
            <button
              key={t}
              className={tab === t ? "on" : ""}
              onClick={() => setTab(t)}
            >
              {t}
            </button>
          ))}
        </nav>
        <div className="spacer" />
        <span className="note">
          {s.connected
            ? `${s.configured?.algo} · L=${s.configured?.L} · ${s.configured?.fs} Hz / ${s.configured?.block}`
            : ""}
        </span>
      </header>
      <main>
        {!s.connected ? (
          <div className="card">
            Start the engine and the service (see README), then this page
            connects automatically.
          </div>
        ) : (
          <>
            {tab === "Overview" && <Overview s={s} />}
            {tab === "Live" && live && <LivePage live={live} />}
            {tab === "Calibration" && <Calibration s={s} />}
            {tab === "Experiments" && (
              <Experiments onSim={s.mode === "SIMULATION"} />
            )}
            {tab === "Settings" && <Settings s={s} />}
          </>
        )}
      </main>
    </div>
  );
}
