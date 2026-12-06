// The shapes the API sends (agent_api/api.py).

export type Stats = {
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
  corrections: number;
  explore_calls: number;
  format_retries: number;
};

export type Chart = {
  kind: "bar" | "line" | "scatter" | "number" | "table";
  x: string | null;
  y: string | null;
  spec: Record<string, unknown> | null; // Vega-Lite, null for "number" and "table"
};

/** A figure of the explanation, and the cell of the result it comes from. */
export type Figure = {
  start: number;
  end: number;
  text: string;
  row: number | null;
  column: number | null;
};

export type Cell = string | number | boolean | null | Cell[] | { [key: string]: Cell };

export type Answer = {
  status: "answered" | "off_topic" | "failed";
  question: string;
  language: "fr" | "en" | null;
  tables: string[];
  sql: string | null;
  columns: string[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  chart: Chart | null;
  explanation: string | null;
  error: string | null;
  stats: Stats;
  figures: Figure[];
};

export type StepDone = { step: string; seconds: number };

export type Clarification = { question: string; choices: string[] };

export type StreamEvent =
  | { type: "start"; thread_id: string; remaining: number | null }
  | ({ type: "step" } & StepDone)
  | ({ type: "clarification" } & Clarification)
  | { type: "answer"; answer: Answer }
  | { type: "error"; message: string };

export type Column = {
  name: string;
  type: string;
  nullable: boolean;
  primary_key: boolean;
  references: string | null; // "table.column" for a foreign key
  description: string | null;
};

export type Table = {
  name: string;
  description: string | null;
  row_estimate: number; // from PostgreSQL's statistics
  columns: Column[];
};

export type ThemeIcon = "bars" | "people" | "truck" | "star";

/** A group of questions to start from (dataset.json on the API's side). */
export type Theme = { title: string; icon?: ThemeIcon; questions: string[] };

/** What the API says about the data. Optional: an older API does not send it. */
export type Dataset = { name: string; summary: string; starters: Theme[] };

export type Schema = { database: string; dataset?: Dataset; tables: Table[] };

export type Example = { question: string; steps: StepDone[]; answer: Answer };
