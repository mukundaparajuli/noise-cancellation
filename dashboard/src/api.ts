export type Tagged = Record<string, number | null | string | boolean>;
export interface Status {
  connected: boolean;
  mode: string;
  state?: string;
  muted?: boolean;
  tripped?: boolean;
  error?: string;
  baseline_ok?: boolean;
  measured?: {
    err_rms: number | null;
    ref_rms: number | null;
    out_rms: number | null;
    baseline_rms: number | null;
    noise_reduction_db: number | null;
    proc_time_us: number | null;
    engine_cpu_pct: number | null;
    xruns: number;
    dropped_telemetry_frames: number;
    calibration_fit_db: number | null;
    end_to_end_latency_ms: number | null;
  };
  estimated?: { io_loop_latency_ms: number; note_latency: string };
  configured?: {
    algo: string;
    L: number;
    mu: number;
    eps: number;
    out_limit: number;
    fs: number;
    block: number;
    noise: string;
    f0: number;
    amp: number;
    p_delay: number;
    mic_noise: number;
  };
  calibration?: { calibrated: boolean; taps: number; source: string };
}
export interface Spectrum {
  f: number[];
  err_db: number[];
  ref_db: number[];
  before: {
    f: number[];
    err_db: number[];
    captured: string;
    source: string;
  } | null;
}
export interface Live {
  type: "live";
  status: Status;
  wave?: { fs: number; ref: number[]; err: number[]; out: number[] };
  spectrum?: Spectrum;
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail ?? `${r.status}`);
  return j as T;
}
export const api = {
  get: <T>(u: string) => req<T>("GET", u),
  post: <T>(u: string, b?: unknown) => req<T>("POST", u, b),
};
export interface AggRow {
  source: string;
  condition: string;
  algorithm: string;
  trials: number;
  stable_trials: number;
  NR_dB_mean: number | null;
  NR_dB_std: number | null;
  conv_time_s_mean: number | null;
  conv_time_s_std: number | null;
  proc_mean_us_mean: number | null;
  cpu_load_pct_mean: number | null;
  xruns: number;
}
export interface ExpInfo {
  id: string;
  name: string;
  state: string;
  error: string | null;
  progress: { done: number; total: number; current: string };
  config: Record<string, any>;
}
export interface ExpResult {
  info: ExpInfo;
  runs: Record<string, any>[];
  aggregate: AggRow[];
}
