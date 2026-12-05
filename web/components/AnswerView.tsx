"use client";

// The answer: the explanation, whose figures lead to the cells and marks they come from,
// then the result as a chart, a table and the SQL, with the CSV and a copy of the SQL.

import { useEffect, useState, type CSSProperties, type KeyboardEvent } from "react";
import { toCSV } from "@/lib/csv";
import { segments } from "@/lib/figures";
import { cellText, displayCell, fileName } from "@/lib/format";
import type { Answer, Cell, Figure } from "@/lib/types";
import styles from "./AnswerView.module.css";
import { Check, Copy, Download, FollowUp } from "./icons";
import { ResultTable } from "./ResultTable";
import { VegaChart } from "./VegaChart";

type View = "chart" | "number" | "table" | "sql";

function viewsOf(answer: Answer): { key: View; label: string }[] {
  const views: { key: View; label: string }[] = [];
  if (answer.chart?.kind === "number" && answer.rows.length > 0) {
    views.push({ key: "number", label: "Result" });
  } else if (answer.chart?.spec) {
    views.push({ key: "chart", label: "Chart" });
  }
  if (answer.columns.length > 0) views.push({ key: "table", label: "Table" });
  if (answer.sql) views.push({ key: "sql", label: "SQL" });
  return views;
}

function chartLabel(answer: Answer): string {
  const chart = answer.chart;
  if (!chart?.x || !chart.y) return "Chart of the result";
  const kind =
    chart.kind === "scatter" ? "Scatter plot" : `${chart.kind[0].toUpperCase()}${chart.kind.slice(1)} chart`;
  return `${kind} of ${chart.y} by ${chart.x}. The Table tab has the same data.`;
}

function Explanation(props: {
  answer: Answer;
  lit: Figure | null;
  onHover: (figure: Figure | null) => void;
  onPick: (figure: Figure) => void;
}) {
  const { answer, lit, onHover, onPick } = props;
  const parts = segments(answer.explanation ?? "", answer.figures);
  let order = 0;
  return (
    <div className={styles.explanation}>
      <p className={styles.prose}>
        {parts.map((part, index) => {
          const figure = part.figure;
          if (!figure || figure.row === null || figure.column === null) {
            return <span key={index}>{part.text}</span>;
          }
          const style = { "--order": order++ } as CSSProperties;
          return (
            <button
              key={index}
              type="button"
              className={styles.figure}
              style={style}
              data-lit={lit === figure || undefined}
              onMouseEnter={() => onHover(figure)}
              onMouseLeave={() => onHover(null)}
              onFocus={() => onHover(figure)}
              onBlur={() => onHover(null)}
              onClick={() => onPick(figure)}
            >
              {part.text}
              <span className="visually-hidden">
                {`, from row ${figure.row + 1}, column ${answer.columns[figure.column]}`}
              </span>
            </button>
          );
        })}
      </p>
      {order > 0 && (
        <p className={styles.legend}>
          <span className={styles.swatch} aria-hidden="true" />
          Highlighted figures come from the result. Point at one to find it in the chart; select
          it to see its cell in the table.
        </p>
      )}
    </div>
  );
}

/** One figure as the whole answer: it counts up to its value once, unless motion is reduced. */
function CountUp({ value, lit }: { value: Cell; lit: boolean }) {
  const [shown, setShown] = useState(typeof value === "number" ? displayCell(0) : displayCell(value));
  useEffect(() => {
    if (typeof value !== "number") return;
    const decimals = (cellText(value).split(".")[1] ?? "").length;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const started = performance.now();
    const duration = still ? 0 : 700;
    let frame = 0;
    const tick = (now: number) => {
      const progress = duration === 0 ? 1 : Math.min((now - started) / duration, 1);
      const eased = 1 - (1 - progress) ** 3;
      const current = progress === 1 ? value : Number((value * eased).toFixed(decimals));
      setShown(displayCell(current));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return (
    <p className={styles.big} data-lit={lit || undefined}>
      {shown}
    </p>
  );
}

function CopySql({ sql }: { sql: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state === "idle") return;
    const timer = setTimeout(() => setState("idle"), 2500);
    return () => clearTimeout(timer);
  }, [state]);
  const copy = () =>
    navigator.clipboard.writeText(sql).then(
      () => setState("copied"),
      () => setState("failed"),
    );
  return (
    <>
      <button type="button" className={styles.action} data-done={state === "copied" || undefined} onClick={copy}>
        {state === "copied" ? <Check size={16} /> : <Copy size={16} />}
        {state === "copied" ? "Copied" : "Copy SQL"}
      </button>
      <span className="visually-hidden" role="status">
        {state === "copied" && "SQL copied."}
        {state === "failed" && "The browser refused to copy: select the SQL in its tab."}
      </span>
    </>
  );
}

function download(answer: Answer) {
  // The byte order mark tells spreadsheets the file is UTF-8 (São Paulo, not SÃ£o Paulo).
  const blob = new Blob(["﻿", toCSV(answer.columns, answer.rows)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName(answer.question);
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function rowsText(answer: Answer): string {
  const count = answer.rows.length;
  if (answer.truncated) return `First ${count} rows of more`;
  return `${count} row${count === 1 ? "" : "s"}`;
}

function shapeOf(answer: Answer): string {
  const chart = answer.chart;
  const xType = (chart?.spec?.encoding as Record<string, { type?: string }> | undefined)?.x?.type;
  if (chart?.kind === "bar") return xType === "nominal" ? "bars" : "columns";
  if (chart?.kind === "line") return "line";
  return "points";
}

function FollowUps({ questions, onPick }: { questions: string[]; onPick: (question: string) => void }) {
  return (
    <div className={styles.followUps}>
      <p className={styles.followTitle}>Ask next</p>
      <ul className={styles.followList}>
        {questions.map((question, index) => (
          <li key={question} style={{ "--order": index } as CSSProperties}>
            <button type="button" className={styles.follow} onClick={() => onPick(question)}>
              <FollowUp size={16} />
              {question}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

type Props = {
  answer: Answer;
  idBase: string;
  followUps: string[];
  onFollowUp: (question: string) => void;
};

export function AnswerView({ answer, idBase, followUps, onFollowUp }: Props) {
  const views = viewsOf(answer);
  const [view, setView] = useState<View | undefined>(views[0]?.key);
  const [hovered, setHovered] = useState<Figure | null>(null);
  const [pinned, setPinned] = useState<Figure | null>(null);
  const lit = hovered ?? pinned;

  if (answer.status === "off_topic") {
    return <p className={styles.note}>{answer.explanation}</p>;
  }

  function pick(figure: Figure) {
    setPinned(figure);
    setView("table");
  }

  function onTabKey(event: KeyboardEvent<HTMLDivElement>) {
    const index = views.findIndex((candidate) => candidate.key === view);
    const moves: Record<string, number> = {
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: views.length - 1,
    };
    if (!(event.key in moves)) return;
    event.preventDefault();
    const target = views[(moves[event.key] + views.length) % views.length];
    setView(target.key);
    document.getElementById(`${idBase}-tab-${target.key}`)?.focus();
  }

  function panel(key: View) {
    switch (key) {
      case "chart":
        return (
          <VegaChart
            spec={answer.chart!.spec!}
            label={chartLabel(answer)}
            lit={lit?.row ?? null}
            shape={shapeOf(answer)}
          />
        );
      case "number": {
        const column = Math.max(answer.columns.indexOf(answer.chart?.y ?? ""), 0);
        return (
          <div className={styles.number}>
            <CountUp value={answer.rows[0][column]} lit={lit?.row === 0 && lit.column === column} />
            <p className={styles.bigLabel}>{answer.columns[column]}</p>
          </div>
        );
      }
      case "table":
        return <ResultTable columns={answer.columns} rows={answer.rows} lit={lit} pinned={pinned} />;
      case "sql":
        return (
          <pre className={styles.sql}>
            <code>{answer.sql}</code>
          </pre>
        );
    }
  }

  return (
    <div className={styles.answer}>
      {answer.explanation && <Explanation answer={answer} lit={lit} onHover={setHovered} onPick={pick} />}
      {answer.status === "failed" && answer.error && (
        <p className={styles.failure}>
          Last error from the database: <code>{answer.error}</code>
        </p>
      )}

      {views.length > 0 && (
        <div className={styles.result}>
          <div className={styles.toolbar}>
            <div className={styles.tabs} role="tablist" aria-label="Views of the result" onKeyDown={onTabKey}>
              {views.map(({ key, label }) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  id={`${idBase}-tab-${key}`}
                  aria-selected={view === key}
                  aria-controls={`${idBase}-panel-${key}`}
                  tabIndex={view === key ? 0 : -1}
                  className={styles.tab}
                  onClick={() => setView(key)}
                >
                  {label}
                </button>
              ))}
            </div>
            {answer.columns.length > 0 && (
              <div className={styles.actions}>
                <span className={styles.meta}>{rowsText(answer)}</span>
                <button type="button" className={styles.action} onClick={() => download(answer)}>
                  <Download size={16} />
                  <span className="visually-hidden">Download </span>CSV
                </button>
                {answer.sql && <CopySql sql={answer.sql} />}
              </div>
            )}
          </div>
          {views.map(({ key }) => (
            <div
              key={key}
              role="tabpanel"
              id={`${idBase}-panel-${key}`}
              aria-labelledby={`${idBase}-tab-${key}`}
              hidden={view !== key}
              tabIndex={0}
              className={styles.panel}
            >
              {view === key && panel(key)}
            </div>
          ))}
        </div>
      )}

      {followUps.length > 0 && <FollowUps questions={followUps} onPick={onFollowUp} />}
    </div>
  );
}
