// How values are written in the interface.

import type { Cell } from "./types";

/** A cell as the database gave it: no rounding, no grouping (a year stays 2017). */
export function cellText(cell: Cell): string {
  if (cell === null) return "null";
  if (typeof cell === "object") return JSON.stringify(cell);
  return String(cell);
}

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });

export function compactCount(count: number): string {
  return compact.format(count);
}

/** The CSV's file name, from the question: "Combien de clients par État ?" gives
 * combien-de-clients-par-etat.csv. */
export function fileName(question: string): string {
  const slug = question
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "") // the accents, split from their letters by NFD
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/, "");
  return `${slug || "result"}.csv`;
}

const GROUP_FROM = 10_000; // below, a number may be a year: 2017 stays 2017
const grouped = new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 });

/** A cell in the result table: large numbers with their digits grouped, all else as given. */
export function displayCell(cell: Cell): string {
  if (typeof cell === "number" && Math.abs(cell) >= GROUP_FROM) return grouped.format(cell);
  return cellText(cell);
}
