import { useEffect, useState } from "react";

/** Reference palette from the dataviz skill. Slot order is the CVD-safety mechanism: keep it. */
const CAT_LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const CAT_DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
const SEQ_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"];

export type Mode = "light" | "dark";

export interface Theme {
  mode: Mode;
  cat: string[];
  seq: string[];
  surface: string;
  text: string;
  text2: string;
  grid: string;
  axis: string;
}

export function themeFor(mode: Mode): Theme {
  // Inks match the "Analyst grid" CSS tokens in styles.css.
  return mode === "dark"
    ? { mode, cat: CAT_DARK, seq: [...SEQ_BLUE].reverse(), surface: "#181b20", text: "#e8eaed", text2: "#9aa3ae", grid: "#2a2f37", axis: "#3a414b" }
    : { mode, cat: CAT_LIGHT, seq: SEQ_BLUE, surface: "#ffffff", text: "#16191d", text2: "#5a626d", grid: "#e6e9ee", axis: "#c9ced6" };
}

export function useTheme(): Theme {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const [mode, setMode] = useState<Mode>(mq.matches ? "dark" : "light");
  useEffect(() => {
    const on = (e: MediaQueryListEvent) => setMode(e.matches ? "dark" : "light");
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [mq]);
  return themeFor(mode);
}

/** Zone colours: fixed per entity, identical in every view. */
export const ZONE_SLOT: Record<string, number> = { HU: 0, AT: 1, SK: 2, UA: 3, RO: 4, RS: 5, HR: 6, SI: 7 };
export const zoneColor = (t: Theme, zone: string) => t.cat[ZONE_SLOT[zone] ?? 0];

/** Generation groups, listed bottom-to-top in the stack. Colours are the reverse of the slot
 * order, which keeps every adjacent pair validated (reversal preserves adjacency). */
export const GEN_GROUPS: { key: string; slot: number; members: string[] }[] = [
  { key: "Coal & lignite", slot: 7, members: ["Fossil brown coal / lignite", "Fossil hard coal", "Fossil coal-derived gas", "Fossil oil shale", "Fossil peat"] },
  { key: "Nuclear", slot: 6, members: ["Nuclear"] },
  { key: "Biomass & geothermal", slot: 5, members: ["Biomass", "Geothermal", "Other renewables"] },
  { key: "Other", slot: 4, members: [] }, // everything not listed elsewhere
  { key: "Solar", slot: 3, members: ["Solar"] },
  { key: "Wind", slot: 2, members: ["Wind onshore", "Wind offshore"] },
  { key: "Gas", slot: 1, members: ["Fossil gas"] },
  { key: "Hydro", slot: 0, members: ["Hydro Run-of-River", "Hydro water reservoir", "Hydro pumped storage", "Hydro pumped storage consumption"] },
];

export function genGroup(name: string): string {
  for (const g of GEN_GROUPS) if (g.members.includes(name)) return g.key;
  return "Other";
}

/** Forecast view: actual in primary ink; methods in slot order. */
export const METHOD_SLOT: Record<string, number> = { model: 0, tso: 1, naive_7d: 2, naive_2d: 3, tso_adj: 4 };
