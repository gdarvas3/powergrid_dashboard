import { useEffect, useState } from "react";

export interface Series {
  name: string;
  values: (number | null)[];
}

export interface SeriesPayload {
  resolution: string;
  unit: string;
  timestamps: number[];
  series: Series[];
  missing?: string[];
  other_currency?: Record<string, string>;
  load?: Series[];
  zone?: string;
}

export interface Latest {
  ts: number | null;
  value: number | null;
}

export interface Overview {
  generated_at: number;
  hu: {
    load: Latest | null;
    load_forecast: Latest | null;
    price: Latest | null;
    price_max_today: Latest | null;
    net_import: Latest | null;
    net_import_7d_avg: number | null;
    renewable_share: Latest | null;
    backtest_mape: number | null;
  };
  borders: ({ zone: string; name: string } & Latest)[];
  prices: { zone: string; name: string; now: Latest | null; today_avg: number | null; tomorrow_avg: number | null }[];
}

export interface Metric {
  mae: number;
  mape: number;
  rmse: number;
  bias: number;
  n: number;
}

export interface Metrics {
  methods: Record<string, string>;
  period: [string, string];
  overall: Record<string, Metric>;
  overall_hourly: Record<string, Metric>;
  by_hour: Record<string, Record<string, Metric>>;
  by_day_type: Record<string, Record<string, Metric>>;
  by_month: Record<string, Record<string, Metric>>;
  generated_at: string;
}

export interface Status {
  entsoe_enabled: boolean;
  market_source: string;
  jobs: Record<string, { last_success?: string; last_attempt?: string; error?: string | null; rows?: number }>;
  datasets: { dataset: string; zone: string; rows: number; last_ts: string; last_fetch: string }[];
}

export interface Range {
  start: string; // YYYY-MM-DD, local
  end: string; // inclusive
}

export function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** Static build (GitHub Pages): there is no backend, `pgd export-static` has written every response to data/*.json. */
export const IS_STATIC = import.meta.env.VITE_STATIC_DATA === "1";

/** File for an API URL; names are built the same way in backend/pgd/static_export.py. */
export function staticPath(url: string): string {
  const u = new URL(url, "http://localhost");
  const p = u.searchParams;
  const parts = [u.pathname.replace(/^\/api\//, "").replaceAll("/", "-")];
  const [start, end] = [p.get("start"), p.get("end")];
  // Preset windows run from N days back to tomorrow, so the span identifies the window.
  if (start && end) parts.push(`${Math.round((Date.parse(end) - Date.parse(start)) / 86400e3) - 1}d`);
  for (const k of ["zone", "zones", "res"]) if (p.get(k)) parts.push(p.get(k)!);
  return `${import.meta.env.BASE_URL}data/${parts.join(".")}.json`;
}

/** Fetch JSON; keeps the previous data while refetching (no skeleton flash). */
export function useApi<T>(url: string | null): { data: T | null; error: string | null; loading: boolean } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!url) return;
    const ctrl = new AbortController();
    setLoading(true);
    fetch(IS_STATIC ? staticPath(url) : url, { signal: ctrl.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(String(e.message ?? e));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [url]);
  return { data, error, loading };
}

const TZ = "Europe/Budapest";
const fmtCache = new Map<string, Intl.DateTimeFormat>();
function fmt(opts: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = JSON.stringify(opts);
  if (!fmtCache.has(key)) fmtCache.set(key, new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...opts }));
  return fmtCache.get(key)!;
}

export function formatTs(ms: number, resolution = "15min"): string {
  if (resolution === "D") return fmt({ year: "numeric", month: "short", day: "numeric", weekday: "short" }).format(ms);
  return fmt({ month: "short", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit" }).format(ms);
}

export function formatAxis(ms: number, spanMs: number): string {
  if (spanMs <= 2 * 86400e3) return fmt({ hour: "2-digit", minute: "2-digit" }).format(ms);
  if (spanMs <= 120 * 86400e3) return fmt({ month: "short", day: "numeric" }).format(ms);
  return fmt({ year: "2-digit", month: "short" }).format(ms);
}

export function localHour(ms: number): number {
  return Number(fmt({ hour: "2-digit", hourCycle: "h23" }).format(ms));
}

export function localDate(ms: number): string {
  return fmt({ year: "numeric", month: "2-digit", day: "2-digit" }).format(ms).split("/").reverse().join("-");
}

export function todayLocal(offsetDays = 0): string {
  return localDate(Date.now() + offsetDays * 86400e3);
}

export const num = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || !Number.isFinite(v) ? "–" : v.toLocaleString("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits });
