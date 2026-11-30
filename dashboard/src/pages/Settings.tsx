import { useEffect, useState } from "react";
import { api, Status } from "../api";
import { useAction } from "../ui";

export default function Settings({ s }: { s: Status }) {
  const { run, view } = useAction();
  const c = s.configured;
  const [f, setF] = useState<any>({});
  useEffect(() => { if (c && !Object.keys(f).length) setF({ ...c }); }, [c]);
  if (!c) return <div className="card">Engine not connected.</div>;
  const on = s.state === "anc_on", sim = s.mode === "SIMULATION";
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const inp = (k: string, label: string, step = "any", dis = false) => <label className="f">{label}<input type="number" step={step} disabled={dis} value={f[k] ?? ""} onChange={(e) => set(k, +e.target.value)} /></label>;
  const apply = (keys: string[]) => run(() => api.post("/api/params", Object.fromEntries(keys.map((k) => [k, f[k]]))), "Applied");
  return (
    <>
      <div className="card"><h2>Adaptive filter <span className="tag configured">configured</span></h2>
        <div className="row">
          <label className="f">Algorithm<select disabled={on} value={f.algo ?? ""} onChange={(e) => set("algo", e.target.value.toLowerCase())}>{["LMS", "NLMS", "FxLMS", "FxNLMS"].map((a) => <option key={a} value={a}>{a}</option>)}</select></label>
          {inp("L", "Filter length (taps)", "1", on)}{inp("mu", "Step size μ")}{inp("out_limit", "Output limit (0–1 FS)", "0.05")}
          <button className="btn primary" onClick={() => apply(["algo", "L", "mu", "out_limit"])}>Apply</button></div>
        <p className="note">Algorithm and length can only change while ANC is off. μ is normalised for NLMS/FxNLMS (must be &lt; 2; ~0.01 for tones, ~0.1 for broadband) and absolute for LMS/FxLMS. The engine rejects unsafe values.</p></div>
      <div className="card"><h2>Audio device <span className="tag configured">configured at engine start</span></h2>
        <div className="grid"><div>Source<br /><b>{s.mode}</b></div><div>Sample rate<br /><b>{c.fs} Hz</b></div><div>Block size<br /><b>{c.block} samples</b></div></div>
        <p className="note">Device, sample rate and block size are set when the engine starts (<code>anc_engine --mode alsa --cap-dev … --play-dev … --fs … --block …</code>) because changing them requires reopening the audio device and recalibrating. Runtime selection is not implemented yet.</p></div>
      <div className="card"><h2>Noise source (simulation only)</h2>
        {!sim && <p className="note">Hardware mode: the noise source is external; these controls are disabled.</p>}
        <div className="row">
          <label className="f">Type<select disabled={!sim} value={f.noise ?? ""} onChange={(e) => set("noise", e.target.value)}>{["tone", "multitone", "broadband", "off"].map((a) => <option key={a}>{a}</option>)}</select></label>
          {inp("f0", "Tone frequency (Hz)", "any", !sim)}{inp("amp", "Amplitude", "0.05", !sim)}{inp("p_delay", "Primary path delay (samples) — acoustic path change", "1", !sim)}{inp("mic_noise", "Mic noise (RMS)", "0.001", !sim)}
          <button className="btn" disabled={!sim} onClick={() => apply(["noise", "f0", "amp", "p_delay", "mic_noise"])}>Apply</button></div>
        <p className="note">After changing noise settings, re-measure the baseline.</p></div>
      {view}
    </>
  );
}
