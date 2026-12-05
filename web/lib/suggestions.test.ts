import { describe, expect, it } from "vitest";
import { STARTERS, followUps } from "./suggestions";
import type { Answer } from "./types";

function answer(change: Partial<Answer>): Answer {
  return {
    status: "answered",
    question: "q",
    language: "en",
    tables: [],
    sql: "SELECT 1",
    columns: ["x", "y"],
    rows: [],
    row_count: 0,
    truncated: false,
    chart: null,
    explanation: "e",
    error: null,
    stats: { llm_calls: 1, input_tokens: 1, output_tokens: 1, corrections: 0, explore_calls: 0, format_retries: 0 },
    figures: [],
    ...change,
  };
}

describe("STARTERS", () => {
  it("offers a few questions on each theme, in English and in French", () => {
    expect(STARTERS.length).toBeGreaterThanOrEqual(3);
    const questions = STARTERS.flatMap((theme) => theme.questions);
    expect(new Set(questions).size).toBe(questions.length);
    expect(questions.every((question) => question.length <= 120)).toBe(true);
    expect(questions.some((question) => /[éèà]|Quel/.test(question))).toBe(true);
  });
});

describe("followUps", () => {
  const rows = (count: number) => Array.from({ length: count }, (_, i) => [`c${i}`, i]);

  it("proposes the top 10 of a long result, in the answer's language", () => {
    expect(followUps(answer({ rows: rows(40) }))).toContain("Keep only the top 10.");
    expect(followUps(answer({ rows: rows(40), language: "fr" }))).toContain("Garde seulement les 10 premiers.");
  });

  it("proposes the share of each bar and the highest point of a line", () => {
    const bars = answer({ rows: rows(5), chart: { kind: "bar", x: "x", y: "y", spec: {} } });
    expect(followUps(bars)).toContain("What share of the total is each one?");
    const line = answer({ rows: rows(12), chart: { kind: "line", x: "x", y: "y", spec: {} } });
    expect(followUps(line)).toContain("Which period was the highest?");
  });

  it("proposes nothing after a refusal or a failure", () => {
    expect(followUps(answer({ status: "off_topic", rows: rows(40) }))).toEqual([]);
    expect(followUps(answer({ status: "failed", rows: rows(40) }))).toEqual([]);
  });
});
