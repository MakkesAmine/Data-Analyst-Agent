import { compile } from "vega-lite";
import { describe, expect, it } from "vitest";
import { presentSpec } from "./chart";

type Layer = {
  name?: string;
  mark: Record<string, unknown>;
  encoding?: Record<string, unknown>;
  transform?: { filter?: string; calculate?: string }[];
};
type Shown = Record<string, unknown> & { layer: Layer[]; encoding: Record<string, Record<string, unknown>> };

function spec(mark: string, xType: string, rows: [string | number, number][]) {
  return {
    mark,
    data: { values: rows.map(([x, n]) => ({ category: x, n })) },
    encoding: {
      x: { field: "category", type: xType, title: "category", ...(mark === "bar" && xType === "nominal" ? { sort: "-y" } : {}) },
      y: { field: "n", type: "quantitative", title: "n" },
      tooltip: [{ field: "category" }, { field: "n" }],
    },
  };
}

const STATES: [string, number][] = [["SP", 40302], ["RJ", 12384], ["MG", 11259]];
const MONTHS: [string, number][] = [["2017-01", 800], ["2017-02", 1780], ["2017-03", 2682]];

describe("presentSpec", () => {
  it("lays category bars on their side, largest first, thin with a rounded end", () => {
    const api = spec("bar", "nominal", STATES);
    const shown = presentSpec(api) as Shown;
    expect(shown.encoding.y).toMatchObject({
      field: "category",
      type: "nominal",
      sort: { field: "n", op: "sum", order: "descending" },
    });
    expect(shown.encoding.x).toMatchObject({ field: "n", type: "quantitative" });
    const bar = shown.layer[1].mark;
    expect(bar).toMatchObject({ type: "bar", cornerRadiusEnd: 4 });
    expect(bar.height as number).toBeLessThanOrEqual(24);
    expect(api.encoding.x.field).toBe("category"); // the API's spec is not changed
  });

  it("draws a light track behind each bar, up to the largest value", () => {
    const shown = presentSpec(spec("bar", "nominal", STATES)) as Shown;
    const track = shown.layer.find((layer) => layer.name === "track") as Layer;
    expect(track.mark).toMatchObject({ type: "bar", color: "#E3E6F6" });
    // Both ends: with x alone, Vega-Lite draws a bar of no width at the largest value.
    expect(track.encoding?.x).toMatchObject({ datum: 0 });
    expect(track.encoding?.x2).toMatchObject({ datum: 40302 });
  });

  it("names its layers, so that the page can animate them", () => {
    const bars = presentSpec(spec("bar", "nominal", STATES)) as Shown;
    expect(bars.layer.map((layer) => layer.name)).toEqual(["track", "bars", "labels"]);
    const line = presentSpec(spec("line", "temporal", MONTHS)) as Shown;
    expect(line.layer.map((layer) => layer.name)).toEqual(["line", "points", "labels"]);
  });

  it("keeps time periods upright as columns no wider than 24 px", () => {
    const shown = presentSpec(spec("bar", "ordinal", MONTHS)) as Shown;
    expect(shown.encoding.x.field).toBe("category");
    expect(JSON.stringify(shown.layer[1].mark.width)).toContain("24");
  });

  it("writes only the largest value, at the tip of its bar", () => {
    const shown = presentSpec(spec("bar", "nominal", STATES)) as Shown;
    const label = shown.layer[2];
    expect(label.mark).toMatchObject({ type: "text" });
    expect(JSON.stringify(label.encoding)).toContain("datum.__row === 0");
  });

  it("keeps the bars sorted once Vega-Lite merges the bars and their labels", () => {
    const warnings: string[] = [];
    const logger = {
      level: () => logger,
      warn: (...message: unknown[]) => warnings.push(message.join(" ")),
      error: (message: string) => warnings.push(message),
      info: () => logger,
      debug: () => logger,
    };
    const compiled = compile(presentSpec(spec("bar", "nominal", STATES)) as never, { logger: logger as never });
    expect(warnings.filter((warning) => warning.includes("sort"))).toEqual([]);
    const y = compiled.spec.scales?.find((scale) => scale.name === "y");
    expect(y?.domain).toMatchObject({ sort: { op: "sum", field: "n", order: "descending" } });
  });

  it("draws a line 2 px wide with ringed points and its last value", () => {
    const shown = presentSpec(spec("line", "temporal", MONTHS)) as Shown;
    const [line, points, label] = shown.layer;
    expect(line.mark).toMatchObject({ type: "line", strokeWidth: 2, strokeCap: "round" });
    expect(points.mark).toMatchObject({ type: "point", filled: true, strokeWidth: 2 });
    expect(points.mark.size as number).toBeGreaterThanOrEqual(64);
    expect(JSON.stringify(label.encoding)).toContain("datum.__row === 2");
  });

  it("numbers each row, so that a figure of the explanation can light up its mark", () => {
    const shown = presentSpec(spec("bar", "nominal", STATES)) as Shown;
    const values = (shown.data as { values: Record<string, unknown>[] }).values;
    expect(values.map((row) => row.__row)).toEqual([0, 1, 2]);
    expect(shown.params).toEqual([{ name: "lit", value: -1 }]);
    expect(JSON.stringify(shown.layer[1].encoding)).toContain("lit");
  });

  it("writes large values compactly on the axis, small ones in full", () => {
    const large = presentSpec(spec("bar", "nominal", STATES)) as Shown;
    expect(large.encoding.x.axis).toMatchObject({ format: "~s" });
    const axis = large.encoding.x.axis as { labelExpr: string };
    expect(axis.labelExpr).toContain("datum.value === 0 ? '0'"); // not "0M"
    expect(large.encoding.x.axis).toMatchObject({ tickCount: 5 }); // a few round ticks
    const small = presentSpec(spec("bar", "nominal", [["a", 4.1], ["b", 3.9]])) as Shown;
    // Not ",": Vega adds a precision taken from the ticks, and 8000 then reads "8e+3".
    expect(small.encoding.x.axis).toMatchObject({ format: ",~r" });
  });

  it("draws a scatter plot with points, in the interface's fonts and colours", () => {
    const shown = presentSpec(spec("scatter", "quantitative", [[1, 2], [3, 4]])) as Shown;
    expect(shown.layer[0].mark).toMatchObject({ type: "point" });
    expect(shown.width).toBe("container");
    const config = shown.config as Record<string, Record<string, unknown>>;
    expect(config.font).toMatch(/Atkinson Hyperlegible Next/);
    expect((config.axis as Record<string, unknown>).titleFont).toMatch(/Bricolage Grotesque/);
    expect(config.mark.color).toBe("#2E3DBA");
  });
});
