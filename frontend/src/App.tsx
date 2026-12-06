import { useEffect, useState } from "react";
import { IS_STATIC, todayLocal, useApi, type Range, type Status } from "./api";
import { useTheme } from "./theme";
import { Overview } from "./views/Overview";
import { Generation } from "./views/Generation";
import { Flows } from "./views/Flows";
import { Prices } from "./views/Prices";
import { Forecast } from "./views/Forecast";

const VIEWS = [
  { key: "overview", label: "Overview" },
  { key: "generation", label: "Generation" },
  { key: "flows", label: "Flows" },
  { key: "prices", label: "Prices" },
  { key: "forecast", label: "Forecast" },
] as const;
type View = (typeof VIEWS)[number]["key"];

const WINDOWS = [
  { key: "2d", label: "Today + tomorrow", back: 0 },
  { key: "7d", label: "7 days", back: 7 },
  { key: "30d", label: "30 days", back: 30 },
  { key: "90d", label: "90 days", back: 90 },
  { key: "365d", label: "12 months", back: 365 },
] as const;

const ZONES = [
  ["HU", "Hungary"],
  ["AT", "Austria"],
  ["SK", "Slovakia"],
  ["UA", "Ukraine"],
  ["RO", "Romania"],
  ["RS", "Serbia"],
  ["HR", "Croatia"],
  ["SI", "Slovenia"],
];

function windowRange(back: number): Range {
  // End on tomorrow so published day-ahead prices and forecasts are always in view.
  return { start: todayLocal(-back), end: todayLocal(1) };
}

function viewFromHash(): View {
  const h = window.location.hash.slice(1);
  return (VIEWS.find((v) => v.key === h)?.key ?? "overview") as View;
}

export default function App() {
  const t = useTheme();
  const [view, setView] = useState<View>(viewFromHash());
  const [win, setWin] = useState<string>("7d");
  const [range, setRange] = useState<Range>(windowRange(7));
  const [zone, setZone] = useState("HU");
  const status = useApi<Status>("/api/status").data;

  useEffect(() => {
    const on = () => setView(viewFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const pickWindow = (key: string) => {
    setWin(key);
    const w = WINDOWS.find((x) => x.key === key);
    if (w) setRange(windowRange(w.back));
  };

  const showZone = view === "generation" || view === "prices";
  const lastLoad = status?.datasets.find((d) => d.dataset === "load" && d.zone === "HU")?.last_fetch;
  const failing = status ? Object.entries(status.jobs).filter(([, j]) => j.error) : [];

  return (
    <div className="app">
      <header className="top">
        <h1>CEE power · Hungary and neighbours</h1>
        <nav aria-label="Views">
          {VIEWS.map((v) => (
            <a key={v.key} href={`#${v.key}`} className={v.key === view ? "active" : ""} aria-current={v.key === view ? "page" : undefined}>
              {v.label}
            </a>
          ))}
        </nav>
        <div className="controls" role="toolbar" aria-label="Filters">
          <label className="control">
            Window
            <select value={win} onChange={(e) => pickWindow(e.target.value)}>
              {WINDOWS.map((w) => (
                <option key={w.key} value={w.key}>
                  {w.label}
                </option>
              ))}
              {!IS_STATIC && <option value="custom">Custom…</option>}
            </select>
          </label>
          {win === "custom" && (
            <span className="control">
              <input type="date" aria-label="From" value={range.start} max={range.end} onChange={(e) => setRange({ ...range, start: e.target.value })} />
              to
              <input type="date" aria-label="To" value={range.end} min={range.start} onChange={(e) => setRange({ ...range, end: e.target.value })} />
            </span>
          )}
          {showZone && (
            <label className="control">
              {view === "prices" ? "Heatmap zone" : "Zone"}
              <select value={zone} onChange={(e) => setZone(e.target.value)}>
                {ZONES.map(([c, n]) => (
                  <option key={c} value={c}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </header>

      <main>
        {view === "overview" && <Overview t={t} range={range} />}
        {view === "generation" && <Generation t={t} range={range} zone={zone} />}
        {view === "flows" && <Flows t={t} range={range} />}
        {view === "prices" && <Prices t={t} range={range} zone={zone} />}
        {view === "forecast" && <Forecast t={t} range={range} />}
      </main>

      <footer>
        <p>
          Data: <a href="https://www.mavir.hu/web/mavir/rendszerterheles">MAVIR</a> (Hungarian load and MAVIR forecast) ·{" "}
          {status?.entsoe_enabled ? (
            <a href="https://transparency.entsoe.eu">ENTSO-E Transparency Platform</a>
          ) : (
            <a href="https://energy-charts.info">Energy-Charts</a>
          )}{" "}
          (prices, generation, flows) · <a href="https://open-meteo.com">Open-Meteo</a> (weather forecasts, CC BY 4.0). Times are Europe/Budapest.
        </p>
        <p>
          {lastLoad ? `Last refresh ${new Date(lastLoad).toLocaleString("en-GB", { timeZone: "Europe/Budapest" })}.` : ""}{" "}
          {failing.length > 0 && <span className="warn">⚠ {failing.length} source(s) failing: {failing.map(([k]) => k).join(", ")}</span>}
        </p>
      </footer>
    </div>
  );
}
