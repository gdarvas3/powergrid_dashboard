import type * as echarts from "echarts";
import { formatAxis, formatTs, num } from "./api";
import type { Theme } from "./theme";

export interface LineSpec {
  name: string;
  values: (number | null)[];
  color: string;
  width?: number;
  area?: boolean;
  stack?: string;
  dashed?: boolean;
}

const FONT = '"Source Sans 3", system-ui, -apple-system, "Segoe UI", sans-serif';

/** Time-series option: one y-axis, hairline grid, crosshair tooltip in Budapest time. */
export function timeSeries(
  t: Theme,
  timestamps: number[],
  lines: LineSpec[],
  opts: { unit: string; resolution: string; digits?: number; directLabels?: boolean; zeroLine?: boolean; min?: number } = {
    unit: "",
    resolution: "15min",
  },
): echarts.EChartsOption {
  const span = timestamps.length ? timestamps[timestamps.length - 1] - timestamps[0] : 0;
  const digits = opts.digits ?? 0;
  const label = (v: unknown) => `${num(v as number, digits)} ${opts.unit}`;
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: t.text2 },
    animation: false,
    // top leaves room for the legend row and, below it, the y-axis unit.
    grid: { left: 8, right: opts.directLabels ? 104 : 16, top: 64, bottom: 8, containLabel: true },
    legend: {
      top: 0,
      left: 0,
      type: "scroll",
      icon: "roundRect",
      itemWidth: 12,
      itemHeight: 12,
      textStyle: { color: t.text2, fontSize: 12 },
      pageTextStyle: { color: t.text2 },
    },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: t.axis, width: 1 } },
      backgroundColor: t.surface,
      borderColor: t.grid,
      textStyle: { color: t.text, fontSize: 12 },
      formatter: (params: unknown) => {
        const ps = params as { axisValue: number; marker: string; seriesName: string; value: [number, number | null] }[];
        if (!ps.length) return "";
        const rows = ps
          .filter((p) => p.value[1] !== null && p.value[1] !== undefined)
          .map((p) => `<div class="tt-row">${p.marker}<span>${p.seriesName}</span><b>${label(p.value[1])}</b></div>`)
          .join("");
        return `<div class="tt-head">${formatTs(ps[0].axisValue, opts.resolution)}</div>${rows}`;
      },
    },
    xAxis: {
      type: "time",
      axisLine: { lineStyle: { color: t.axis } },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: { color: t.text2, hideOverlap: true, formatter: (v: number) => formatAxis(v, span) },
    },
    yAxis: {
      type: "value",
      name: opts.unit,
      min: opts.min,
      // Stacked areas need a zero baseline; plain lines (load, prices) read better scaled to the data.
      scale: opts.min === undefined && !lines.some((l) => l.area),
      nameTextStyle: { color: t.text2, align: "left" },
      axisLabel: { color: t.text2, formatter: (v: number) => num(v) },
      splitLine: { lineStyle: { color: t.grid, width: 1 } },
    },
    series: [
      ...lines.map((l) => ({
        type: "line" as const,
        name: l.name,
        data: timestamps.map((ts, i) => [ts, l.values[i]]),
        showSymbol: false,
        symbolSize: 8,
        connectNulls: false,
        stack: l.stack,
        color: l.color,
        lineStyle: l.area ? { width: 1, color: t.surface } : { width: l.width ?? 2, color: l.color, type: l.dashed ? ("dashed" as const) : ("solid" as const) },
        areaStyle: l.area ? { color: l.color, opacity: 0.9 } : undefined,
        emphasis: { disabled: true },
        endLabel: opts.directLabels ? { show: true, color: t.text2, formatter: "{a}", fontSize: 11 } : undefined,
        stackStrategy: "samesign" as const,
      })),
      ...(opts.zeroLine
        ? [
            {
              type: "line" as const,
              name: "",
              data: [],
              silent: true,
              markLine: { symbol: "none", silent: true, label: { show: false }, lineStyle: { color: t.axis, width: 1, type: "solid" as const }, data: [{ yAxis: 0 }] },
            },
          ]
        : []),
    ],
  };
}

/** Lines over a category axis (e.g. hour of day). */
export function categoryLines(t: Theme, cats: string[], lines: LineSpec[], unit: string, digits = 0): echarts.EChartsOption {
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: t.text2 },
    animation: false,
    grid: { left: 8, right: 16, top: 64, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 12, textStyle: { color: t.text2, fontSize: 12 } },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: t.axis, width: 1 } },
      backgroundColor: t.surface,
      borderColor: t.grid,
      textStyle: { color: t.text, fontSize: 12 },
      valueFormatter: (v) => `${num(v as number, digits)} ${unit}`,
    },
    xAxis: { type: "category", data: cats, boundaryGap: false, axisLine: { lineStyle: { color: t.axis } }, axisTick: { show: false }, axisLabel: { color: t.text2 } },
    yAxis: {
      type: "value",
      name: unit,
      min: 0,
      nameTextStyle: { color: t.text2, align: "left" },
      axisLabel: { color: t.text2, formatter: (v: number) => num(v) },
      splitLine: { lineStyle: { color: t.grid, width: 1 } },
    },
    series: lines.map((l) => ({
      type: "line" as const,
      name: l.name,
      data: l.values,
      color: l.color,
      showSymbol: false,
      symbolSize: 8,
      lineStyle: { width: l.width ?? 2, color: l.color },
      emphasis: { disabled: true },
    })),
  };
}

/** Day x hour heatmap on the sequential ramp. */
export function heatmap(t: Theme, days: string[], cells: [number, number, number | null][], unit: string): echarts.EChartsOption {
  const vals = cells.map((c) => c[2]).filter((v): v is number => v !== null);
  const lo = vals.length ? Math.min(...vals) : 0;
  const hi = vals.length ? Math.max(...vals) : 1;
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: t.text2 },
    animation: false,
    grid: { left: 8, right: 16, top: 16, bottom: 56, containLabel: true },
    tooltip: {
      backgroundColor: t.surface,
      borderColor: t.grid,
      textStyle: { color: t.text, fontSize: 12 },
      formatter: (p: unknown) => {
        const v = (p as { value: [number, number, number | null] }).value;
        return `<div class="tt-head">${days[v[0]]} ${String(v[1]).padStart(2, "0")}:00</div><b>${num(v[2], 2)} ${unit}</b>`;
      },
    },
    xAxis: { type: "category", data: days, axisLabel: { color: t.text2, hideOverlap: true }, axisLine: { lineStyle: { color: t.axis } }, axisTick: { show: false } },
    yAxis: {
      type: "category",
      data: Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`),
      inverse: true,
      axisLabel: { color: t.text2, interval: 2 },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    visualMap: {
      min: lo,
      max: hi,
      calculable: false,
      orient: "horizontal",
      left: "center",
      bottom: 0,
      itemWidth: 12,
      itemHeight: 200,
      text: [`${num(hi)} ${unit}`, `${num(lo)}`],
      textStyle: { color: t.text2 },
      inRange: { color: t.seq },
    },
    series: [
      {
        type: "heatmap",
        data: cells,
        itemStyle: { borderColor: t.surface, borderWidth: 1 },
        emphasis: { itemStyle: { borderColor: t.text, borderWidth: 1 } },
      },
    ],
  };
}

/** Horizontal bars, one colour per entity. */
export function hbars(t: Theme, rows: { name: string; value: number; color: string }[], unit: string, digits = 1): echarts.EChartsOption {
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: t.text2 },
    animation: false,
    grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
    tooltip: {
      backgroundColor: t.surface,
      borderColor: t.grid,
      textStyle: { color: t.text, fontSize: 12 },
      formatter: (p: unknown) => {
        const x = p as { name: string; value: number };
        return `${x.name}: <b>${num(x.value, digits)} ${unit}</b>`;
      },
    },
    xAxis: { type: "value", show: false },
    yAxis: { type: "category", data: rows.map((r) => r.name), inverse: true, axisLabel: { color: t.text }, axisLine: { show: false }, axisTick: { show: false } },
    series: [
      {
        type: "bar",
        data: rows.map((r) => ({ value: r.value, itemStyle: { color: r.color, borderRadius: [0, 4, 4, 0] } })),
        barWidth: 14,
        label: { show: true, position: "right", color: t.text2, formatter: (p: unknown) => `${num((p as { value: number }).value, digits)}${unit}` },
      },
    ],
  };
}
