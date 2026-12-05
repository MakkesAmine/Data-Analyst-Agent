"use client";

// The rows of the result. The cell a figure of the explanation comes from lights up, with
// its row number and its column name.

import { useEffect, useRef, useState } from "react";
import { displayCell } from "@/lib/format";
import type { Cell, Figure } from "@/lib/types";
import styles from "./AnswerView.module.css";

const FIRST_ROWS = 200; // more rows on demand: up to 1,000 can come back

type Props = { columns: string[]; rows: Cell[][]; lit: Figure | null; pinned: Figure | null };

export function ResultTable({ columns, rows, lit, pinned }: Props) {
  const [all, setAll] = useState(false);
  const pinnedCell = useRef<HTMLTableCellElement>(null);
  const shown = all ? rows.length : Math.max(FIRST_ROWS, (pinned?.row ?? -1) + 1);
  const numeric = columns.map(
    (_, j) =>
      rows.some((row) => typeof row[j] === "number") &&
      rows.every((row) => row[j] === null || typeof row[j] === "number"),
  );

  useEffect(() => {
    pinnedCell.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [pinned]);

  return (
    <>
      <div className={styles.tableWrap} role="region" aria-label="Result table" tabIndex={0}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col" className={styles.rowNumber}>
                <span className="visually-hidden">Row</span>
              </th>
              {columns.map((column, j) => (
                <th key={j} scope="col" data-num={numeric[j] || undefined} data-lit={lit?.column === j || undefined}>
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, shown).map((row, i) => (
              <tr key={i} data-lit={lit?.row === i || undefined}>
                <th scope="row" className={styles.rowNumber}>
                  {i + 1}
                </th>
                {row.map((cell, j) => {
                  const on = lit?.row === i && lit.column === j;
                  const isPinned = pinned?.row === i && pinned.column === j;
                  return (
                    <td
                      key={j}
                      ref={isPinned ? pinnedCell : undefined}
                      data-num={numeric[j] || undefined}
                      data-null={cell === null || undefined}
                      data-lit={on || undefined}
                    >
                      {displayCell(cell)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown < rows.length && (
        <button type="button" className={styles.more} onClick={() => setAll(true)}>
          Show all {rows.length} rows
        </button>
      )}
    </>
  );
}
