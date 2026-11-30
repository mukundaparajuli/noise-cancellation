import { api, Status } from "../api";
import { Tile, fmt, useAction } from "../ui";

export default function Overview({ s }: { s: Status }) {
  const { run, view } = useAction();
  const m = s.measured, c = s.configured, on = s.state === "anc_on";
  const stateLabel = s.tripped ? "GUARD TRIPPED — muted" : s.muted && !on ? "idle (muted)" : s.state?.replace(/_/g, " ");
  return (
    <>
      <div className="card">
        <div className="row">
          <div><div className="note">ANC status</div><div style={{ fontSize: 22, fontWeight: 600 }}>{stateLabel ?? "—"}</div></div>
          <div className="spacer" />
          <button className="btn" disabled={s.state !== "idle"} onClick={() => run(() => api.post("/api/baseline?seconds=2"), "Measuring ANC-off baseline (2 s)…")}>1 · Measure baseline (ANC off)</button>
          <button className="btn primary" disabled={!s.baseline_ok || s.state !== "idle"} onClick={() => run(() => api.post("/api/anc/on"))}>2 · ANC on</button>
          <button className="btn" disabled={!on} onClick={() => run(() => api.post("/api/anc/off"))}>ANC off</button>
          <button className="btn danger" onClick={() => run(() => api.post("/api/mute"))}>EMERGENCY MUTE</button>
        </div>
        {view}
        {!s.baseline_ok && <p className="note">Measure the ANC-off baseline first: noise reduction is always relative to it, at the same microphone position and noise settings.</p>}
      </div>
      <div className="grid">
        <Tile label="Noise reduction" tag="measured" value={fmt(m?.noise_reduction_db)} unit="dB" hint="20·log10(RMS_off / RMS_on) at the error microphone — the controlled point, so optimistic elsewhere" />
        <Tile label="Residual (error mic)" tag="measured" value={fmt(m?.err_rms, 4)} unit="RMS FS" />
        <Tile label="Baseline (ANC off)" tag="measured" value={fmt(m?.baseline_rms, 4)} unit="RMS FS" />
        <Tile label="Processing time / period" tag="measured" value={fmt(m?.proc_time_us, 1)} unit="µs" />
        <Tile label="Engine CPU" tag="measured" value={fmt(m?.engine_cpu_pct, 1)} unit="%" />
        <Tile label="Audio xruns" tag="measured" value={m?.xruns} />
        <Tile label="Loop latency" tag="estimated" value={fmt(s.estimated?.io_loop_latency_ms, 2)} unit="ms" hint={s.estimated?.note_latency} />
        <Tile label="End-to-end latency" tag="measured" value={fmt(m?.end_to_end_latency_ms)} unit="ms" hint="needs a hardware loopback measurement" />
        <Tile label="Algorithm" tag="configured" value={c?.algo} />
        <Tile label="Filter length" tag="configured" value={c?.L} unit="taps" />
        <Tile label="Step size μ" tag="configured" value={c?.mu} hint="normalised for NLMS/FxNLMS, absolute for LMS/FxLMS" />
        <Tile label="Sample rate / block" tag="configured" value={c ? `${c.fs} / ${c.block}` : null} unit="Hz / samples" />
        <Tile label="Output limit" tag="configured" value={c?.out_limit} unit="FS" />
        <Tile label="Secondary path fit" tag="measured" value={fmt(m?.calibration_fit_db)} unit="dB (lower = better)" />
      </div>
      <p className="note">Tags: <b>measured</b> = from the engine's ADC/timers, <b>estimated</b> = derived, <b>configured</b> = a parameter you set. SPL is not shown: the on-board mic is not calibrated.</p>
    </>
  );
}
