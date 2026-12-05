import { describe, expect, it } from "vitest";
import { cellText, compactCount, displayCell, fileName } from "./format";

describe("cellText", () => {
  it("shows values as the database gave them", () => {
    expect(cellText(96096)).toBe("96096");
    expect(cellText(6735.5)).toBe("6735.5");
    expect(cellText("sao paulo")).toBe("sao paulo");
    expect(cellText(true)).toBe("true");
    expect(cellText(null)).toBe("null");
    expect(cellText([1, "a"])).toBe('[1,"a"]');
  });
});

describe("compactCount", () => {
  it("rounds large counts for the tables list", () => {
    expect(compactCount(99441)).toBe("99.4K");
    expect(compactCount(1000163)).toBe("1M");
    expect(compactCount(71)).toBe("71");
  });
});

describe("fileName", () => {
  it("names the CSV after the question, without accents or punctuation", () => {
    expect(fileName("Combien de clients par État ?")).toBe("combien-de-clients-par-etat.csv");
    expect(fileName("Top 5 states, by revenue (2017)")).toBe("top-5-states-by-revenue-2017.csv");
    expect(fileName("???")).toBe("result.csv");
  });
});

describe("displayCell", () => {
  it("groups the digits of large numbers and leaves the rest as it is", () => {
    expect(displayCell(1258681.34)).toBe("1,258,681.34");
    expect(displayCell(-12345)).toBe("-12,345");
    expect(displayCell(2017)).toBe("2017"); // a year stays a year
    expect(displayCell(9999.5)).toBe("9999.5");
    expect(displayCell(0.000123)).toBe("0.000123");
    expect(displayCell("4869f7a5dfa277a7dca6462dcf3b52b2")).toBe("4869f7a5dfa277a7dca6462dcf3b52b2");
    expect(displayCell(null)).toBe("null");
  });
});
