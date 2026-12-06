import { useState, type ReactNode } from "react";
import { formatTs, num, type Series } from "../api";

interface TableData {
  timestamps: number[];
  labels?: string[]; // used instead of timestamps when given
  series: Series[];
  resolution: string;
  digits?: number;
}

/** A chart card: title, subtitle, chart, and a table-view twin of the same data. */
export function Card({
  title,
  subtitle,
  children,
  table,
  dim,
  wide,
}: {
  title: string;
  subtitle?: ReactNode;
  children: ReactNode;
  table?: TableData;
  dim?: boolean;
  wide?: boolean;
}) {
  const [showTable, setShowTable] = useState(false);
  return (
    <section className={`card${wide ? " wide" : ""}`} style={{ opacity: dim ? 0.55 : 1 }}>
      <header className="card-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <p className="sub">{subtitle}</p>}
        </div>
        {table && (
          <button className="ghost" onClick={() => setShowTable((s) => !s)} aria-pressed={showTable}>
            {showTable ? "Chart" : "Table"}
          </button>
        )}
      </header>
      {showTable && table ? <DataTable {...table} /> : children}
    </section>
  );
}

export function DataTable({ timestamps, labels, series, resolution, digits = 0 }: TableData) {
  const rows = labels ?? timestamps.map((ts) => formatTs(ts, resolution));
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{labels ? "" : "Time (Budapest)"}</th>
            {series.map((s) => (
              <th key={s.name}>{s.name}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((label, i) => (
            <tr key={i}>
              <td>{label}</td>
              {series.map((s) => (
                <td key={s.name}>{num(s.values[i], digits)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
