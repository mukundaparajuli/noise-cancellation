import { Live } from "../api";
import { Legend, Plot, Tile, fmt, useColors } from "../ui";

export default function LivePage({ live }: { live: Live }) {
  const c = useColors(), w = live.wave, sp = live.spectrum, m = live.status.measured;
  const t = w ? w.ref.map((_, i) => (1000 * i) / w.fs) : [];
  const wave = (y: number[] | undefined, color: string, name: string) => (
    <div className="card"><h2>{name}</h2>
      <Plot height={170} data={[{ x: t, y: y ?? [], type: "scatter", mode: "lines", line: { color, width: 2 } }]}
        layout={{ xaxis: { title: { text: "ms" } }, yaxis: { range: [-1, 1], title: { text: "full scale" } } }} /></div>);
  return (
    <>
      <div className="grid">
        <Tile label="Reference mic RMS" tag="measured" value={fmt(m?.ref_rms, 4)} />
        <Tile label="Error mic RMS" tag="measured" value={fmt(m?.err_rms, 4)} />
        <Tile label="Cancellation output RMS" tag="measured" value={fmt(m?.out_rms, 4)} />
        <Tile label="Noise reduction" tag="measured" value={fmt(m?.noise_reduction_db)} unit="dB" />
      </div>
      <div className="cols">
        {wave(w?.ref, c.s1, "Reference microphone")}
        {wave(w?.err, c.s2, "Error microphone (residual)")}
        {wave(w?.out, c.s3, "Cancellation output (to speaker)")}
        <div className="card" style={{ gridColumn: "1 / -1" }}><h2>Spectrum — before vs after ANC</h2>
          <Legend items={[{ name: "reference", color: c.s1 }, { name: "error, ANC off (baseline)", color: c.ink2, dash: true }, { name: "error, live", color: c.s2 }]} />
          <Plot height={200} data={[
            { x: sp?.f, y: sp?.ref_db, type: "scatter", mode: "lines", line: { color: c.s1, width: 1.5 } },
            ...(sp?.before ? [{ x: sp.before.f, y: sp.before.err_db, type: "scatter", mode: "lines", line: { color: c.ink2, width: 2, dash: "dash" } }] : []),
            { x: sp?.f, y: sp?.err_db, type: "scatter", mode: "lines", line: { color: c.s2, width: 2 } }]}
            layout={{ xaxis: { title: { text: "Hz" }, range: [0, 4000] }, yaxis: { title: { text: "dB re FS²/Hz (relative)" }, range: [-140, -20] } }} />
          <p className="note">{sp?.before ? `Baseline spectrum captured ${sp.before.captured} (${sp.before.source}).` : "Measure a baseline to see the before curve."} Relative level — not calibrated SPL.</p></div>
      </div>
    </>
  );
}
