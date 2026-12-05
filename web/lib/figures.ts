// The explanation cut into plain text and the figures that come from a cell of the result.

import type { Figure } from "./types";

export type Segment = { text: string; figure?: Figure };

/** Offsets count characters; the explanations have no character outside the BMP, where
 * Python's and JavaScript's counts would differ. */
export function segments(text: string, figures: Figure[]): Segment[] {
  const placed = figures
    .filter((f) => f.row !== null && f.column !== null)
    .filter((f) => 0 <= f.start && f.start < f.end && f.end <= text.length)
    .sort((a, b) => a.start - b.start);
  const parts: Segment[] = [];
  let at = 0;
  for (const figure of placed) {
    if (figure.start < at) continue; // overlaps the figure before
    if (figure.start > at) parts.push({ text: text.slice(at, figure.start) });
    parts.push({ text: text.slice(figure.start, figure.end), figure });
    at = figure.end;
  }
  if (at < text.length) parts.push({ text: text.slice(at) });
  return parts;
}
