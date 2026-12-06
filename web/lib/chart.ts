// The Vega-Lite spec the API sends, drawn the interface's way:
// - category bars lie on their side, largest first; time periods stay upright as columns;
// - thin marks (bars at most 24 px, 4 px rounded end, lines 2 px, ringed points);
// - one value written on the chart, at the largest bar or the end of the line;
// - each row numbered (__row) so that a figure of the explanation lights up its mark.

type Field = { field?: string; type?: string; title?: string; [key: string]: unknown };
type Spec = Record<string, unknown>;
type Row = Record<string, unknown>;

export const CHART_FONT =
  "'Atkinson Hyperlegible Next Variable', 'Atkinson Hyperlegible Next', system-ui, sans-serif";
const DISPLAY_FONT = "'Bricolage Grotesque Variable', 'Bricolage Grotesque', system-ui, sans-serif";
const INK = "#18212B";
const GRAPHITE = "#55606B";
const PAPER = "#EEF1F2";
const RULE = "#C5CDD2";
const GRID = "#DCE2E5";
const ULTRAMARINE = "#2E3DBA";
const WASH = "#E3E6F6"; // the track behind a bar: ultramarine at about 12 %

const BAR_THICKNESS = 18; // within the 24 px cap
const COLUMN_WIDTH = { expr: "min(24, bandwidth('x') * 0.7)" };
const ROW_STEP = 30;
const COMPACT_FROM = 10_000; // axis ticks in full below, compact (10K) from there

const CONFIG = {
  font: CHART_FONT,
  background: null,
  view: { stroke: null },
  padding: { left: 0, right: 8, top: 8, bottom: 0 },
  mark: { color: ULTRAMARINE },
  axis: {
    labelColor: GRAPHITE,
    labelFontSize: 12,
    labelLimit: 240,
    titleColor: INK,
    titleFont: DISPLAY_FONT,
    titleFontSize: 12,
    titleFontWeight: 600,
    titlePadding: 10,
    domainColor: RULE,
    tickColor: RULE,
    gridColor: GRID,
    gridWidth: 1,
  },
  axisBand: { grid: false, ticks: false, domain: false, labelPadding: 8 },
  axisX: { labelAngle: 0 },
};

// The lit mark stands out; the others step back while a figure is selected.
const LIT = "datum.__row === lit";
const OPACITY = { condition: { test: `lit < 0 || ${LIT}`, value: 1 }, value: 0.35 };
const COLOR = { condition: { test: LIT, value: INK }, value: ULTRAMARINE };

function valuesOf(spec: Spec): Row[] {
  return ((spec.data as { values?: Row[] } | undefined)?.values ?? []).map((row, index) => ({
    ...row,
    __row: index,
  }));
}

function numbers(rows: Row[], column: string | undefined): number[] {
  return rows.map((row) => Number(column === undefined ? NaN : row[column])).filter(Number.isFinite);
}

function indexOfMax(rows: Row[], column: string | undefined): number {
  let best = -1;
  rows.forEach((row, index) => {
    const value = Number(column === undefined ? NaN : row[column]);
    if (Number.isFinite(value) && (best < 0 || value > Number(rows[best][column!]))) best = index;
  });
  return best;
}

/** The row furthest along x: ISO dates and numbers both sort correctly. */
function indexOfLast(rows: Row[], column: string | undefined): number {
  let last = -1;
  rows.forEach((row, index) => {
    const value = column === undefined ? undefined : row[column];
    if (value === null || value === undefined) return;
    if (last < 0 || (value as string | number) > (rows[last][column!] as string | number)) last = index;
  });
  return last;
}

type Format = { axis: Record<string, unknown>; label: (value: string) => string };

/** Axis and label formats for the value column, from its largest absolute value. */
function formats(rows: Row[], column: string | undefined): Format {
  const largest = Math.max(0, ...numbers(rows, column).map(Math.abs));
  if (largest < COMPACT_FROM) {
    // ",~r" and not ",": Vega adds a precision taken from the ticks, and "," then gives "8e+3".
    return { axis: { format: ",~r", tickCount: 5 }, label: (value) => `format(${value}, ',.4~r')` };
  }
  return {
    // Vega gives every tick the prefix of the largest: zero would read "0M".
    axis: {
      format: "~s",
      labelExpr: "datum.value === 0 ? '0' : replace(datum.label, 'k', 'K')",
      tickCount: 5,
    },
    label: (value) => `replace(format(${value}, '.3~s'), 'k', 'K')`,
  };
}

/** The value written on the chart, computed for every row (__label) and shown only on the
 * rows `shown` selects. Filtering the label layer instead would give it other rows than the
 * bars, and Vega-Lite drops the sort of a scale shared by layers of different rows. */
function labelOf(column: string, format: Format) {
  const value = `datum[${JSON.stringify(column)}]`; // the raw column name, not the escaped field
  return { calculate: format.label(value), as: "__label" };
}

function shownWhen(test: string) {
  return { text: { condition: { test, field: "__label" }, value: "" } };
}

export function presentSpec(spec: Spec): Spec {
  const encoding = (spec.encoding ?? {}) as Record<string, Field>;
  const rows = valuesOf(spec);
  const { x, y, ...rest } = encoding;
  const valueColumn = y?.title;
  const format = formats(rows, valueColumn);
  const largest = Math.max(0, ...numbers(rows, valueColumn));
  const base = {
    ...spec,
    data: { values: rows },
    transform: valueColumn === undefined ? [] : [labelOf(valueColumn, format)],
    params: [{ name: "lit", value: -1 }],
    width: "container",
    autosize: { type: "fit-x", contains: "padding" },
    config: CONFIG,
  };
  const labelText = { mark: { type: "text", color: INK, fontWeight: 600, fontSize: 12 } };

  if (spec.mark === "bar" && x?.type === "nominal") {
    const top = indexOfMax(rows, valueColumn);
    return {
      ...base,
      mark: undefined,
      height: { step: ROW_STEP },
      encoding: {
        ...rest,
        // Written out: "-x" lets the bars and their labels sort with different aggregates,
        // and Vega-Lite then drops the sort (largest first) altogether.
        y: { ...x, sort: { field: y?.field, op: "sum", order: "descending" } },
        x: { ...y, axis: { ...format.axis, grid: true } },
      },
      layer: [
        {
          name: "track",
          mark: { type: "bar", height: BAR_THICKNESS, cornerRadius: 4, color: WASH },
          encoding: { x: { datum: 0, type: "quantitative" }, x2: { datum: largest } },
        },
        {
          name: "bars",
          mark: { type: "bar", height: BAR_THICKNESS, cornerRadiusEnd: 4 },
          encoding: { color: COLOR, opacity: OPACITY },
        },
        {
          ...labelText,
          name: "labels",
          mark: { ...labelText.mark, align: "left", baseline: "middle", dx: 6 },
          encoding: shownWhen(`datum.__row === ${top} || ${LIT}`),
        },
      ],
    };
  }

  if (spec.mark === "bar") {
    const top = indexOfMax(rows, valueColumn);
    return {
      ...base,
      mark: undefined,
      height: 300,
      encoding: { ...rest, x, y: { ...y, axis: format.axis } },
      layer: [
        {
          name: "track",
          mark: { type: "bar", width: COLUMN_WIDTH, cornerRadius: 4, color: WASH },
          encoding: { y: { datum: 0, type: "quantitative" }, y2: { datum: largest } },
        },
        {
          name: "bars",
          mark: { type: "bar", width: COLUMN_WIDTH, cornerRadiusEnd: 4 },
          encoding: { color: COLOR, opacity: OPACITY },
        },
        {
          ...labelText,
          name: "labels",
          mark: { ...labelText.mark, align: "center", baseline: "bottom", dy: -6 },
          encoding: shownWhen(`datum.__row === ${top} || ${LIT}`),
        },
      ],
    };
  }

  if (spec.mark === "line") {
    const end = indexOfLast(rows, x?.title);
    return {
      ...base,
      mark: undefined,
      height: 300,
      encoding: { ...rest, x, y: { ...y, axis: format.axis } },
      layer: [
        {
          name: "line",
          mark: { type: "line", strokeWidth: 2, strokeCap: "round", strokeJoin: "round" },
        },
        {
          name: "points",
          mark: { type: "point", filled: true, size: 64, stroke: PAPER, strokeWidth: 2 },
          encoding: { color: COLOR, opacity: OPACITY },
        },
        {
          ...labelText,
          name: "labels",
          mark: { ...labelText.mark, align: "left", baseline: "middle", dx: 8 },
          encoding: shownWhen(`datum.__row === ${end} || ${LIT}`),
        },
      ],
    };
  }

  // A scatter plot: points only.
  return {
    ...base,
    mark: undefined,
    height: 300,
    encoding: { ...rest, x: { ...x, axis: formats(rows, x?.title).axis }, y: { ...y, axis: format.axis } },
    layer: [
      {
        name: "points",
        mark: { type: "point", filled: true, size: 64, stroke: PAPER, strokeWidth: 2 },
        encoding: { color: COLOR, opacity: OPACITY },
      },
    ],
  };
}
