// The agent's steps, in the words shown to the user.

import type { Stats, StepDone } from "./types";

const HIDDEN = new Set(["start", "finish"]);

const LABELS: Record<string, [first: string, again: string]> = {
  understand: ["Understood the question", "Understood the question"],
  understand_and_choose: ["Understood the question and chose tables", "Understood again"],
  clarify: ["Took your choice", "Took your choice"],
  choose_tables: ["Chose the tables", "Chose the tables again"],
  explore: ["Looked at sample values", "Looked at more values"],
  write_sql: ["Wrote the SQL", "Rewrote the SQL"],
  verify: ["Checked the SQL", "Checked the SQL"],
  execute: ["Ran the query", "Ran the query"],
  choose_chart: ["Chose a chart", "Chose a chart"],
  explain: ["Explained the result", "Explained the result"],
};

export type TrailItem = { key: string; label: string; seconds: number; attempt: number };

export function trail(steps: StepDone[]): TrailItem[] {
  const seen = new Map<string, number>();
  const items: TrailItem[] = [];
  for (const { step, seconds } of steps) {
    if (HIDDEN.has(step)) continue;
    const attempt = (seen.get(step) ?? 0) + 1;
    seen.set(step, attempt);
    const [first, again] = LABELS[step] ?? [step.replaceAll("_", " "), step.replaceAll("_", " ")];
    items.push({ key: `${step}-${attempt}`, label: attempt === 1 ? first : again, seconds, attempt });
  }
  return items;
}

const counted = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

/** One line for a finished answer: its time, its visible steps, and what the model did. */
export function summary(steps: StepDone[], stats: Stats): string {
  const seconds = steps.reduce((total, { seconds }) => total + seconds, 0);
  const parts = [
    `${seconds.toFixed(1)} s`,
    counted(trail(steps).length, "step"),
    counted(stats.llm_calls, "model call"),
  ];
  if (stats.corrections > 0) parts.push(counted(stats.corrections, "SQL correction"));
  return parts.join(", ");
}

// The stages shown while the agent works, and the graph's steps each one covers.
const STAGES: { key: string; label: string; steps: string[] }[] = [
  { key: "understand", label: "Understand", steps: ["understand", "clarify"] },
  { key: "tables", label: "Choose tables", steps: ["understand_and_choose", "choose_tables", "explore"] },
  { key: "sql", label: "Write SQL", steps: ["write_sql", "verify"] },
  { key: "run", label: "Run", steps: ["execute"] },
  { key: "chart", label: "Chart", steps: ["choose_chart"] },
  { key: "explain", label: "Explain", steps: ["explain"] },
];

export type Stage = { key: string; label: string; state: "done" | "current" | "todo" };

/** Where the agent is: the stage after the last step done. A rewritten query sends it
 * back to "Run", as it really goes back. */
export function stages(steps: StepDone[]): Stage[] {
  let current = 0;
  for (const { step } of steps) {
    const index = STAGES.findIndex((stage) => stage.steps.includes(step));
    if (index >= 0) current = Math.min(index + 1, STAGES.length - 1);
  }
  return STAGES.map(({ key, label }, index) => ({
    key,
    label,
    state: index < current ? "done" : index === current ? "current" : "todo",
  }));
}
