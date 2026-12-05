import { describe, expect, it } from "vitest";
import { segments } from "./figures";
import type { Figure } from "./types";

const figure = (start: number, end: number, text: string, row: number | null = 0): Figure => ({
  start,
  end,
  text,
  row,
  column: row === null ? null : 1,
});

describe("segments", () => {
  it("cuts the explanation around the figures that come from a cell", () => {
    const text = "SP has 2 customers, RJ has 1.";
    const parts = segments(text, [figure(7, 8, "2"), figure(27, 28, "1", 1)]);
    expect(parts.map((part) => part.text)).toEqual(["SP has ", "2", " customers, RJ has ", "1", "."]);
    expect(parts[1].figure?.row).toBe(0);
    expect(parts[3].figure?.row).toBe(1);
  });

  it("leaves a figure without a cell as plain text", () => {
    const parts = segments("Out of 3 rows, 2 match.", [figure(7, 8, "3", null), figure(15, 16, "2")]);
    expect(parts.map((part) => [part.text, part.figure !== undefined])).toEqual([
      ["Out of 3 rows, ", false],
      ["2", true],
      [" match.", false],
    ]);
  });

  it("skips figures that overlap or fall outside the text", () => {
    const parts = segments("Total 120.5", [figure(6, 11, "120.5"), figure(6, 9, "120"), figure(40, 42, "9")]);
    expect(parts.map((part) => part.text)).toEqual(["Total ", "120.5"]);
  });
});
