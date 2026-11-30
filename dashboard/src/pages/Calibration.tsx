import { useEffect, useState } from "react";
import { api, Status } from "../api";
import { Plot, useAction, useColors, fmt } from "../ui";

export default function Calibration({ s }: { s: Status }) {
  const c = useColors(),
    { run, view } = useAction();
  const [ls, setLs] = useState(192),
    [name, setName] = useState("duct-a");
  const [ir, setIr] = useState<{ taps: number[]; fs: number } | null>(null);
  const [profiles, setProfiles] = useState<any[]>([]);
  const busy = s.state === "calibrating";
  const refresh = () => {
    api
      .get<any[]>("/api/profiles")
      .then(setProfiles)
      .catch(() => {});
    if (s.calibration?.calibrated)
      api
        .get<any>("/api/secondary_path")
        .then(setIr)
        .catch(() => {});
  };
  useEffect(refresh, [s.calibration?.calibrated, busy]);
  return (
    <>
      <div className="card">
        <h2>Secondary-path identification</h2>
        <div className="row">
          <label className="f">
            Taps (must exceed block size + physical path)
            <input
              type="number"
              value={ls}
              min={(s.configured?.block ?? 64) + 32}
              onChange={(e) => setLs(+e.target.value)}
            />
          </label>
          <button
            className="btn primary"
            disabled={busy || s.state === "anc_on"}
            onClick={() =>
              run(
                () => api.post(`/api/calibrate?Ls=${ls}`),
                "Calibration started — white-noise probe, noise source off (~6 s)",
              )
            }
          >
            {busy ? "Calibrating…" : "Start calibration"}
          </button>
        </div>
        {busy && (
          <div className="progress" style={{ marginTop: 10 }}>
            <div style={{ width: "100%", animation: "none", opacity: 0.6 }} />
          </div>
        )}
        {view}
        <p className="note">
          Held-out fit: <b>{fmt(s.measured?.calibration_fit_db) ?? "n/a"} dB</b>{" "}
          (lower is better, below −20 dB is good) · source:{" "}
          <b>{s.calibration?.source || "none"}</b>. Recalibrate after any change
          to speaker, microphone, duct, sample rate or block size. The estimate
          includes one block of loop latency by design.
        </p>
      </div>
      <div className="card">
        <h2>Estimated impulse response ŝ(n)</h2>
        <Plot
          height={260}
          data={[
            {
              x: ir?.taps.map((_, i) => (1000 * i) / ir.fs),
              y: ir?.taps,
              type: "scatter",
              mode: "lines",
              line: { color: c.s1, width: 2 },
            },
          ]}
          layout={{
            xaxis: { title: { text: "ms" } },
            yaxis: { title: { text: "amplitude" } },
          }}
        />
        {!ir && <p className="note">No calibration yet.</p>}
      </div>
      <div className="card">
        <h2>Calibration profiles</h2>
        <div className="row">
          <label className="f">
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <button
            className="btn"
            disabled={!s.calibration?.calibrated}
            onClick={() =>
              run(async () => {
                await api.post(`/api/profiles/${name}/save`);
                refresh();
              }, "Saved")
            }
          >
            Save current
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Source</th>
              <th className="n">Rate</th>
              <th className="n">Block</th>
              <th className="n">Taps</th>
              <th>Created</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {profiles.map((p) => (
              <tr key={p.name}>
                <td>{p.name}</td>
                <td>{p.source}</td>
                <td className="n">{p.sample_rate}</td>
                <td className="n">{p.block_size}</td>
                <td className="n">{p.taps}</td>
                <td>{p.created}</td>
                <td>
                  <button
                    className="btn"
                    disabled={s.state === "anc_on"}
                    onClick={() =>
                      run(
                        () => api.post(`/api/profiles/${p.name}/load`),
                        "Loaded",
                      )
                    }
                  >
                    Load
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!profiles.length && (
          <p className="note">
            No saved profiles. Loading refuses a profile whose sample rate or
            block size differs from the engine's.
          </p>
        )}
      </div>
    </>
  );
}
