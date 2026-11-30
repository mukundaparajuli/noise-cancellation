import { useEffect, useState } from "react";
import createPlotlyComponent from "react-plotly.js/factory";
// @ts-ignore - no types for the dist bundle
import Plotly from "plotly.js-basic-dist-min";
const PlotlyComp = createPlotlyComponent(Plotly);

export type Provenance = "measured" | "estimated" | "configured";

export function Tile({ label, value, unit, tag, hint }: { label: string; value: string | number | null | undefined; unit?: string; tag: Provenance; hint?: string }) {
  const missing = value === null || value === undefined || value === "";
  return (
    <div className="card tile" title={hint}>
      <div className="label"><span>{label}</span><span className={`tag ${tag}`}>{tag}</span></div>
      <div className="value">{missing ? <span style={{ color: "var(--ink2)" }}>n/a</span> : <>{value}<span className="unit">{unit}</span></>}</div>
    </div>
  );
}
export const fmt = (v: number | null | undefined, d = 1) => (v === null || v === undefined || !isFinite(v) ? null : v.toFixed(d));

/** Resolve chart colours from CSS variables so Plotly follows light/dark. */
export function useColors() {
  const read = () => { const s = getComputedStyle(document.documentElement); const g = (n: string) => s.getPropertyValue(n).trim();
    return { surface: g("--surface"), ink: g("--ink"), ink2: g("--ink2"), grid: g("--grid"), axis: g("--axis"), s1: g("--s1"), s2: g("--s2"), s3: g("--s3"), s4: g("--s4") }; };
  const [c, setC] = useState(read);
  useEffect(() => { const mq = matchMedia("(prefers-color-scheme: dark)"); const h = () => setC(read()); mq.addEventListener("change", h); return () => mq.removeEventListener("change", h); }, []);
  return c;
}

export function Plot({ data, layout, height = 280 }: { data: any[]; layout?: any; height?: number }) {
  const c = useColors();
  const base = { paper_bgcolor: c.surface, plot_bgcolor: c.surface, font: { color: c.ink2, family: "system-ui,sans-serif", size: 12 }, height, margin: { l: 56, r: 12, t: 8, b: 40 }, showlegend: false,
    xaxis: { gridcolor: c.grid, linecolor: c.axis, zerolinecolor: c.axis, ...(layout?.xaxis ?? {}) }, yaxis: { gridcolor: c.grid, linecolor: c.axis, zerolinecolor: c.axis, ...(layout?.yaxis ?? {}) } };
  return <PlotlyComp data={data} layout={{ ...base, ...layout, xaxis: base.xaxis, yaxis: base.yaxis }} config={{ displaylogo: false, responsive: true, displayModeBar: false }} style={{ width: "100%" }} useResizeHandler />;
}

export function Legend({ items }: { items: { name: string; color: string; dash?: boolean }[] }) {
  return <div className="legend">{items.map((i) => <span key={i.name}><i style={{ background: i.dash ? "transparent" : i.color, borderTop: i.dash ? `2px dashed ${i.color}` : undefined, height: i.dash ? 0 : 3 }} />{i.name}</span>)}</div>;
}

export function Msg({ text, err }: { text: string | null; err?: boolean }) { return text ? <div className={`msg ${err ? "err" : ""}`}>{text}</div> : null; }

export function useAction() {
  const [msg, setMsg] = useState<{ text: string; err: boolean } | null>(null);
  const run = async (fn: () => Promise<unknown>, ok?: string) => { try { await fn(); setMsg(ok ? { text: ok, err: false } : null); } catch (e) { setMsg({ text: String((e as Error).message), err: true }); } };
  return { msg, run, view: <Msg text={msg?.text ?? null} err={msg?.err} /> };
}
