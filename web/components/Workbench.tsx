"use client";

// The page's state: the conversation with the agent, in the order asked. Before the first
// question, the page offers questions to start from above the question box; after it, the
// question box is docked below the latest answer.

import { use, useEffect, useReducer, useRef, useState } from "react";
import { API_URL, ApiError, getQuota, streamTurn } from "@/lib/api";
import { initialState, reduce, type Turn } from "@/lib/conversation";
import { followUps } from "@/lib/suggestions";
import type { Example, Schema } from "@/lib/types";
import { Composer } from "./Composer";
import { Sheet } from "./Sheet";
import { Starters } from "./Starters";
import { TablesPanel } from "./TablesPanel";
import styles from "./Workbench.module.css";

export type Start = { schema: Schema | null; examples: Example[] };

const UNEXPECTED = "The answer could not be read. Try again.";

function scrollBehavior(): ScrollBehavior {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

export function Workbench({ start }: { start: Promise<Start> }) {
  const { schema, examples } = use(start);
  const [state, dispatch] = useReducer(reduce, initialState);
  const [limit, setLimit] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const conversation = useRef<HTMLDivElement>(null);
  const busy = state.turns.some((turn) => turn.phase === "running");
  const started = state.turns.length > 0;
  // Choices are only taken by the latest question of the conversation (not an example).
  const latest = state.turns.findLast((turn) => !turn.example)?.id;

  useEffect(() => {
    let live = true;
    getQuota().then((quota) => {
      if (!live || quota === null) return;
      dispatch({ type: "quota", remaining: quota.remaining });
      setLimit(quota.limit);
    });
    return () => {
      live = false;
    };
  }, []);

  // A new question comes into view at the top of the screen.
  const count = state.turns.length;
  useEffect(() => {
    if (count === 0) return;
    const last = conversation.current?.lastElementChild;
    last?.scrollIntoView({ block: "start", behavior: scrollBehavior() });
  }, [count]);

  async function run(id: string, path: "/api/ask" | "/api/clarify", body: Record<string, unknown>) {
    try {
      await streamTurn(path, body, (event) => dispatch({ type: "event", id, event }));
    } catch (error) {
      const message = error instanceof ApiError ? error.message : UNEXPECTED;
      dispatch({ type: "failed", id, message });
    }
  }

  function ask(question: string) {
    const id = crypto.randomUUID();
    dispatch({ type: "ask", id, question });
    const body = state.threadId ? { question, thread_id: state.threadId } : { question };
    void run(id, "/api/ask", body);
  }

  /** A suggestion goes into the box, ready to ask or to change. */
  function suggest(question: string) {
    setDraft(question);
    field.current?.focus();
  }

  /** A column name, from the tables panel, is added to the question. */
  function addColumn(name: string) {
    setDraft((text) => (text.trim() ? `${text.trimEnd()} ${name}` : name));
    field.current?.focus();
  }

  function choose(turn: Turn, choice: string) {
    dispatch({ type: "choose", id: turn.id, choice });
    void run(turn.id, "/api/clarify", { thread_id: state.threadId, choice });
  }

  const composer = (
    <Composer
      draft={draft}
      fieldRef={field}
      busy={busy}
      offline={schema === null}
      following={state.threadId !== null}
      remaining={state.remaining}
      limit={limit}
      onDraft={setDraft}
      onAsk={ask}
      onReset={() => dispatch({ type: "reset" })}
    />
  );

  return (
    <div className={styles.shell}>
      <TablesPanel schema={schema} onColumn={addColumn} />
      <main id="main" className={styles.main} data-started={started || undefined}>
        <header className={styles.header}>
          <h1 className={styles.title}>Ask the data analyst</h1>
          {!started && (
            <p className={styles.lede}>
              The agent chooses the tables, writes a read-only SQL query, checks it, runs it and
              explains the result. Every highlighted figure leads to the cell it comes from.
            </p>
          )}
        </header>

        {schema === null && (
          <p className={styles.offline} role="alert">
            The API does not answer at {API_URL}. Start it, then reload this page.
          </p>
        )}

        {!started && schema !== null && (
          <Starters
            themes={schema.dataset?.starters ?? []}
            examples={examples}
            onSuggest={suggest}
            onExample={(example) => dispatch({ type: "example", id: crypto.randomUUID(), example })}
          />
        )}

        {started && (
          <div ref={conversation} className={styles.conversation} aria-label="Conversation" role="log">
            {state.turns.map((turn) => (
              <Sheet
                key={turn.id}
                turn={turn}
                canChoose={turn.id === latest && !busy}
                canRetry={!busy && state.remaining !== 0}
                onChoose={(choice) => choose(turn, choice)}
                onRetry={() => ask(turn.question)}
                followUps={turn.id === latest && !busy && turn.answer ? followUps(turn.answer) : []}
                onFollowUp={suggest}
              />
            ))}
          </div>
        )}

        <div className={styles.dock} data-started={started || undefined}>
          {composer}
        </div>
      </main>
    </div>
  );
}

export function WorkbenchLoading() {
  return (
    <div className={styles.shell}>
      <div className={styles.loadingSide} />
      <main className={styles.main}>
        <p className={styles.lede} role="status">
          Reading the tables…
        </p>
      </main>
    </div>
  );
}
