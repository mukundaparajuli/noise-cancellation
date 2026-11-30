import { useEffect, useMemo, useState } from "react";
import { AggRow, ExpInfo, ExpResult, api } from "../api";
import { Legend, Plot, fmt, useAction, useColors } from "../ui";

const ALGOS = ["lms", "nlms", "fxlms", "fxnlms"];
const ALGO_NAME: Record<string, string> = { lms: "LMS", nlms: "NLMS", fxlms: "FxLMS", fxnlms: "FxNLMS" };
const PRESETS = (run_s: number) => ({
  "tone 100 Hz": { noise: "tone", f0: 100, amp: 0.5 }, "tone 250 Hz": { noise: "tone", f0: 250, amp: 0.5 }, "tone 500 Hz": { noise: "tone", f0: 500, amp: 0.5 },
  "tone 1000 Hz": { noise: "tone", f0: 1000, amp: 0.5 }, "tone 2000 Hz": { noise: "tone", f0: 2000, amp: 0.5 },
  "multitone 250+500+1000": { noise: "multitone", amp: 0.5 }, "broadband": { noise: "broadband", amp: 0.5, p_delay: 120 },
  "amplitude ×3 mid-run (500 Hz)": { noise: "tone", f0: 500, amp: 0.3, events: [{ t: run_s / 2, set: { amp: 0.9 } }] },
  "frequency 500→1000 Hz mid-run": { noise: "tone", f0: 500, amp: 0.5, events: [{ t: run_s / 2, set: { f0: 1000 } }] },
  "modified acoustic path mid-run (broadband)": { noise: "broadband", amp: 0.5, p_delay: 120, events: [{ t: run_s / 2, set: { p_delay: 150 } }] },
} as Record<string, any>);

export default function Experiments({ onSim }: { onSim: boolean }) {
  const c = useColors(), { run, view } = useAction();
  const [name, setName] = useState("comparison"), [algos, setAlgos] = useState(["lms", "nlms", "fxlms", "fxnlms"]);
  const [trials, setTrials] = useState(3), [runS, setRunS] = useState(8), [sel, setSel] = useState<string[]>(["tone 500 Hz"]);
  const [list, setList] = useState<ExpInfo[]>([]), [checked, setChecked] = useState<string[]>([]), [results, setResults] = useState<Record<string, ExpResult>>({});
  const refresh = () => api.get<ExpInfo[]>("/api/experiments").then(setList).catch(() => {});
  useEffect(() => { refresh(); const t = setInterval(refresh, 2000); return () => clearInterval(t); }, []);
  useEffect(() => { checked.forEach((id) => { const st = list.find((e) => e.id === id)?.state; if (!results[id] || st === "running") api.get<ExpResult>(`/api/experiments/${id}`).then((r) => setResults((x) => ({ ...x, [id]: r }))).catch(() => {}); }); }, [checked, list]);
  const running = list.find((e) => e.state === "running");
  const presets = PRESETS(runS);
  const start = () => run(async () => {
    const conditions = sel.map((n) => ({ name: n, ...presets[n] }));
    const r = await api.post<ExpInfo>("/api/experiments", { name, algorithms: algos, trials, run_s: runS, baseline_s: 2, conditions });
    setChecked((x) => [r.id, ...x]); refresh();
  });
  const agg: (AggRow & { exp: string })[] = useMemo(() => checked.flatMap((id) => (results[id]?.aggregate ?? []).map((a) => ({ ...a, exp: id.slice(-4) + " " + (results[id]?.info.name ?? "") }))), [checked, results]);
  const conds = [...new Set(agg.map((a) => a.condition + (checked.length > 1 ? ` · ${a.exp}` : "")))];
  const colors: Record<string, string> = { lms: c.s1, nlms: c.s2, fxlms: c.s3, fxnlms: c.s4 };
  const traces = ALGOS.map((al) => {
    const rows = conds.map((cn) => agg.find((a) => a.condition + (checked.length > 1 ? ` · ${a.exp}` : "") === cn && a.algorithm === al));
    return { type: "bar", name: ALGO_NAME[al], x: conds, y: rows.map((r) => r?.NR_dB_mean ?? null), error_y: { type: "data", array: rows.map((r) => r?.NR_dB_std ?? 0), color: c.ink2, thickness: 1.5 },
      marker: { color: colors[al], line: { color: c.surface, width: 2 } } };
  }).filter((t) => t.y.some((v) => v !== null));
  return (
    <>
      <div className="card"><h2>New experiment</h2>
        {!onSim && <p className="note">Hardware mode: noise-condition presets that change the noise source or path are simulation-only; use conditions you can set physically.</p>}
        <div className="row">
          <label className="f">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="f">Trials per cell<input type="number" min={1} max={20} value={trials} onChange={(e) => setTrials(+e.target.value)} /></label>
          <label className="f">ANC run (s)<input type="number" min={3} max={60} value={runS} onChange={(e) => setRunS(+e.target.value)} /></label>
        </div>
        <div className="row" style={{ marginTop: 10 }}><b>Algorithms</b>{ALGOS.map((a) => <label key={a}><input type="checkbox" checked={algos.includes(a)} onChange={(e) => setAlgos(e.target.checked ? [...algos, a] : algos.filter((x) => x !== a))} /> {ALGO_NAME[a]}</label>)}</div>
        <div className="row" style={{ marginTop: 10 }}><b>Conditions</b>{Object.keys(presets).map((n) => <label key={n}><input type="checkbox" checked={sel.includes(n)} onChange={(e) => setSel(e.target.checked ? [...sel, n] : sel.filter((x) => x !== n))} /> {n}</label>)}</div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" disabled={!!running || !algos.length || !sel.length} onClick={start}>Start ({algos.length * sel.length * trials} runs, ≈ {Math.round((algos.length * sel.length * trials * (runS + 5)) / 60)} min)</button>
          {running && <button className="btn" onClick={() => run(() => api.post(`/api/experiments/${running.id}/cancel`))}>Cancel</button>}
        </div>
        {running && <div style={{ marginTop: 10 }}><div className="note">{running.progress.current} — {running.progress.done}/{running.progress.total}</div>
          <div className="progress"><div style={{ width: `${(100 * running.progress.done) / Math.max(1, running.progress.total)}%` }} /></div></div>}
        {view}
        <p className="note">Same noise settings for every algorithm; each run measures its own ANC-off baseline first. Normalised step sizes are used for all four (LMS/FxLMS get μ/(L·P)).</p>
      </div>
      <div className="card"><h2>Runs — tick to compare</h2>
        <table><thead><tr><th /><th>ID</th><th>Name</th><th>State</th><th>Source</th><th className="n">Runs</th><th /></tr></thead><tbody>
          {list.map((e) => <tr key={e.id}><td><input type="checkbox" checked={checked.includes(e.id)} onChange={(ev) => setChecked(ev.target.checked ? [...checked, e.id] : checked.filter((x) => x !== e.id))} /></td>
            <td>{e.id}</td><td>{e.name}</td><td>{e.state}{e.error ? ` — ${e.error}` : ""}</td><td>{e.config.source ?? "?"}</td><td className="n">{e.progress.done}/{e.progress.total}</td>
            <td><a href={`/api/experiments/${e.id}/csv`}>CSV</a></td></tr>)}</tbody></table>
        {!list.length && <p className="note">No experiments yet.</p>}
      </div>
      {agg.length > 0 && <>
        {new Set(agg.map((a) => a.source)).size > 1 && <div className="msg err">Selected runs mix data sources ({[...new Set(agg.map((a) => a.source))].join(", ")}). Do not compare them as like-for-like.</div>}
        <div className="card"><h2>Noise reduction by algorithm (mean ± std over trials) — {[...new Set(agg.map((a) => a.source))].join(", ")} data</h2>
          <Legend items={ALGOS.map((a) => ({ name: ALGO_NAME[a], color: colors[a] }))} />
          <Plot height={340} data={traces} layout={{ barmode: "group", yaxis: { title: { text: "NR (dB)" } }, xaxis: { tickangle: -20 }, margin: { l: 56, r: 12, t: 8, b: 90 } }} />
          <p className="note">Unstable or guard-tripped runs have no bar — see the table. Noise reduction is measured at the error microphone.</p></div>
        <div className="card"><h2>Table</h2><table><thead><tr><th>Condition</th><th>Algorithm</th><th className="n">Trials (stable)</th><th className="n">NR dB</th><th className="n">Convergence s</th><th className="n">Proc µs/period</th><th className="n">CPU load %</th><th className="n">xruns</th></tr></thead><tbody>
          {agg.map((a, i) => <tr key={i}><td>{a.condition}{checked.length > 1 ? ` · ${a.exp}` : ""}</td><td>{ALGO_NAME[a.algorithm]}</td><td className="n">{a.trials} ({a.stable_trials})</td>
            <td className="n">{a.stable_trials ? `${fmt(a.NR_dB_mean)} ± ${fmt(a.NR_dB_std)}` : "unstable"}</td><td className="n">{a.stable_trials ? `${fmt(a.conv_time_s_mean, 2) ?? "—"} ± ${fmt(a.conv_time_s_std, 2) ?? "—"}` : "—"}</td>
            <td className="n">{fmt(a.proc_mean_us_mean)}</td><td className="n">{fmt(a.cpu_load_pct_mean, 2)}</td><td className="n">{a.xruns}</td></tr>)}</tbody></table></div>
      </>}
    </>
  );
}
