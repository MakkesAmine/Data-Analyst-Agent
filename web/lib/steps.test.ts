import { describe, expect, it } from "vitest";
import { stages, summary, trail } from "./steps";

describe("trail", () => {
  it("hides the technical steps and names the others", () => {
    const items = trail([
      { step: "start", seconds: 0 },
      { step: "understand", seconds: 1.04 },
      { step: "execute", seconds: 0.4 },
      { step: "finish", seconds: 0 },
    ]);
    expect(items).toEqual([
      { key: "understand-1", label: "Understood the question", seconds: 1.04, attempt: 1 },
      { key: "execute-1", label: "Ran the query", seconds: 0.4, attempt: 1 },
    ]);
  });

  it("counts the attempts of a corrected query", () => {
    const items = trail([
      { step: "write_sql", seconds: 1 },
      { step: "verify", seconds: 0 },
      { step: "write_sql", seconds: 1 },
    ]);
    expect(items.map((item) => [item.label, item.attempt])).toEqual([
      ["Wrote the SQL", 1],
      ["Checked the SQL", 1],
      ["Rewrote the SQL", 2],
    ]);
  });

  it("shows an unknown step by its name", () => {
    expect(trail([{ step: "new_step", seconds: 0.2 }])[0].label).toBe("new step");
  });
});

describe("summary", () => {
  const stats = { llm_calls: 6, input_tokens: 9000, output_tokens: 400, corrections: 1, explore_calls: 0, format_retries: 0 };
  const steps = [
    { step: "start", seconds: 0.01 },
    { step: "understand", seconds: 1.26 },
    { step: "write_sql", seconds: 2.5 },
    { step: "write_sql", seconds: 2.0 },
    { step: "finish", seconds: 0.01 },
  ];

  it("gives the time, the visible steps, the model calls and the corrections", () => {
    expect(summary(steps, stats)).toBe("5.8 s, 3 steps, 6 model calls, 1 SQL correction");
  });

  it("leaves out what did not happen and uses the singular for one", () => {
    const one = { ...stats, llm_calls: 1, corrections: 0 };
    expect(summary(steps.slice(0, 2), one)).toBe("1.3 s, 1 step, 1 model call");
  });
});

describe("stages", () => {
  const states = (steps: { step: string; seconds: number }[]) =>
    stages(steps).map(({ key, state }) => `${key}:${state}`);

  it("marks the stages done so far and the one being worked on", () => {
    const steps = [
      { step: "start", seconds: 0 },
      { step: "understand", seconds: 1 },
      { step: "choose_tables", seconds: 1 },
    ];
    expect(states(steps)).toEqual([
      "understand:done",
      "tables:done",
      "sql:current",
      "run:todo",
      "chart:todo",
      "explain:todo",
    ]);
  });

  it("starts on understanding, and the demo's combined step covers two stages", () => {
    expect(states([{ step: "start", seconds: 0 }])[0]).toBe("understand:current");
    const demo = states([{ step: "understand_and_choose", seconds: 1 }]);
    expect(demo.slice(0, 3)).toEqual(["understand:done", "tables:done", "sql:current"]);
  });

  it("goes back to the SQL while a failed query is rewritten", () => {
    const steps = ["understand", "choose_tables", "write_sql", "verify", "execute", "write_sql"].map(
      (step) => ({ step, seconds: 1 }),
    );
    expect(states(steps).slice(2, 4)).toEqual(["sql:done", "run:current"]);
  });
});
