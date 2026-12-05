import { describe, expect, it } from "vitest";
import { toCSV } from "./csv";

describe("toCSV", () => {
  it("quotes only the fields that need it", () => {
    const csv = toCSV(
      ["state", "note"],
      [
        ["SP", 'says "fast", ok'],
        ["RJ", "two\nlines"],
        ["MG", null],
      ],
    );
    expect(csv).toBe('state,note\r\nSP,"says ""fast"", ok"\r\nRJ,"two\nlines"\r\nMG,\r\n');
  });

  it("keeps numbers as they are and writes other values as JSON", () => {
    expect(toCSV(["n", "x"], [[-3.5, [1, 2]]])).toBe('n,x\r\n-3.5,"[1,2]"\r\n');
  });

  it("stops a spreadsheet from running text as a formula", () => {
    expect(toCSV(["c"], [["=SUM(A1)"], ["+1"], ["@x"], ["-2 items"]])).toBe(
      "c\r\n'=SUM(A1)\r\n'+1\r\n'@x\r\n'-2 items\r\n",
    );
  });
});
