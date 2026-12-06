"use client";

// The tables the agent can read, with their columns: what a question can be about.
// A search narrows them; a column name can be added to the question.

import { Fragment, useState } from "react";
import { compactCount } from "@/lib/format";
import type { Schema, Table } from "@/lib/types";
import { Database, Lock, Search } from "./icons";
import styles from "./TablesPanel.module.css";

/** A long name may wrap after its underscores, never inside a word. */
function breakable(name: string) {
  return name.split("_").map((part, index, parts) => (
    <Fragment key={index}>
      {part}
      {index < parts.length - 1 && (
        <>
          _<wbr />
        </>
      )}
    </Fragment>
  ));
}

function matches(table: Table, query: string): boolean {
  if (!query) return true;
  const text = [table.name, ...table.columns.map((column) => column.name)].join(" ").toLowerCase();
  return text.includes(query.toLowerCase());
}

type Props = { schema: Schema | null; onColumn: (name: string) => void };

export function TablesPanel({ schema, onColumn }: Props) {
  const [open, setOpen] = useState(false); // narrow screens only: wide ones always show it
  const [query, setQuery] = useState("");
  const tables = schema?.tables ?? [];
  const shown = tables.filter((table) => matches(table, query.trim()));

  return (
    <aside className={styles.panel} aria-labelledby="tables-title">
      <div className={styles.brand}>
        <span className={styles.logo} aria-hidden="true">
          <Database size={18} />
        </span>
        <span className={styles.brandName}>Data analyst</span>
        <button
          type="button"
          className={styles.toggle}
          aria-expanded={open}
          aria-controls="tables-body"
          onClick={() => setOpen(!open)}
        >
          {open ? "Hide the tables" : `Tables (${tables.length})`}
        </button>
      </div>

      <div id="tables-body" className={styles.body} data-open={open}>
        {schema && (
          <section className={styles.dataset} aria-labelledby="dataset-name">
            <h2 id="dataset-name" className={styles.datasetName}>
              {schema.dataset?.name || schema.database}
            </h2>
            {schema.dataset?.summary && (
              <p className={styles.datasetSummary}>{schema.dataset.summary}</p>
            )}
            <dl className={styles.facts}>
              <dt>Database</dt>
              <dd>
                <code>{schema.database}</code>
              </dd>
              <dt>Engine</dt>
              <dd>PostgreSQL</dd>
            </dl>
          </section>
        )}
        <p className={styles.readOnly}>
          <Lock size={14} />
          Read only: the agent cannot change the data.
        </p>

        <div className={styles.head}>
          <h2 id="tables-title" className={styles.title}>
            Tables <span className={styles.count}>{tables.length}</span>
          </h2>
        </div>
        <label className={styles.search}>
          <Search size={16} />
          <span className="visually-hidden">Find a table or a column</span>
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a table or a column"
            className={styles.searchField}
          />
        </label>

        <ul className={styles.tables}>
          {shown.map((table) => (
            <li key={table.name}>
              <details className={styles.table} open={query.trim() ? true : undefined}>
                <summary className={styles.summary}>
                  <code className={styles.name}>{breakable(table.name)}</code>
                  {table.row_estimate > 0 && (
                    <span className={styles.rows}>{compactCount(table.row_estimate)}</span>
                  )}
                </summary>
                {table.description && <p className={styles.description}>{table.description}</p>}
                <ul className={styles.columns}>
                  {table.columns.map((column) => (
                    <li key={column.name} className={styles.column}>
                      <p className={styles.columnHead}>
                        <button
                          type="button"
                          className={styles.columnName}
                          onClick={() => onColumn(column.name)}
                          title="Add to the question"
                        >
                          {breakable(column.name)}
                          <span className="visually-hidden">, add to the question</span>
                        </button>
                        <span className={styles.type}>{column.type}</span>
                        {column.primary_key && <span className={styles.key}>key</span>}
                      </p>
                      {column.references && (
                        <p className={styles.detail}>
                          Links to <code>{column.references}</code>
                        </p>
                      )}
                      {column.description && <p className={styles.detail}>{column.description}</p>}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ul>
        {shown.length === 0 && tables.length > 0 && (
          <p className={styles.none}>No table or column matches “{query.trim()}”.</p>
        )}
      </div>
    </aside>
  );
}
