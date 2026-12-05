"use client";

// One turn of the conversation: the question in a bubble, then the agent's panel: its
// progress, the choice it asks for, then the answer or what went wrong.

import { useEffect, useState } from "react";
import type { Turn } from "@/lib/conversation";
import { stages, summary, trail } from "@/lib/steps";
import type { StepDone } from "@/lib/types";
import { AnswerView } from "./AnswerView";
import { Database } from "./icons";
import styles from "./Sheet.module.css";

type Props = {
  turn: Turn;
  canChoose: boolean; // only the latest question of the conversation can still take a choice
  canRetry: boolean;
  followUps: string[];
  onChoose: (choice: string) => void;
  onRetry: () => void;
  onFollowUp: (question: string) => void;
};

function announcement(turn: Turn): string {
  if (turn.phase === "clarifying") return "The agent needs a choice.";
  if (turn.phase === "done" && !turn.example) return "The answer is ready.";
  return "";
}

/** While the agent works: where it is, for how long, and where the answer will appear. */
function Working({ steps }: { steps: StepDone[] }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  const list = stages(steps);
  const current = list.find((stage) => stage.state === "current");
  return (
    <div className={styles.working}>
      <div className={styles.workingHead}>
        <p className={styles.now} aria-live="polite">
          <span className={styles.pulse} aria-hidden="true" />
          {current?.label ?? "Working"}
        </p>
        <p className={styles.elapsed}>{seconds} s</p>
      </div>
      <ol className={styles.stages} aria-label="Progress">
        {list.map((stage, index) => (
          <li
            key={stage.key}
            className={styles.stage}
            data-state={stage.state}
            aria-current={stage.state === "current" ? "step" : undefined}
          >
            <span className={styles.stageNumber}>{index + 1}</span>
            {stage.label}
          </li>
        ))}
      </ol>
      <div className={styles.placeholder} aria-hidden="true">
        <span className={styles.placeholderLine} />
        <span className={styles.placeholderLine} data-short />
        <span className={styles.placeholderChart} />
      </div>
    </div>
  );
}

function StepList({ turn }: { turn: Turn }) {
  return (
    <ol className={styles.steps}>
      {trail(turn.steps).map((item, index) => (
        <li key={item.key} className={styles.step}>
          <span className={styles.number}>{index + 1}</span>
          <span>{item.label}</span>
          <span className={styles.seconds}>{item.seconds.toFixed(1)} s</span>
        </li>
      ))}
    </ol>
  );
}

/** A finished answer: its time and effort as chips, which open the list of steps. */
function Effort({ turn }: { turn: Turn }) {
  if (!turn.answer || turn.steps.length === 0) return null;
  const chips = summary(turn.steps, turn.answer.stats).split(", ");
  return (
    <details className={styles.effort}>
      <summary className={styles.effortSummary} aria-label={`How it was answered: ${chips.join(", ")}`}>
        {chips.map((chip) => (
          <span key={chip} className={styles.chip}>
            {chip}
          </span>
        ))}
      </summary>
      <StepList turn={turn} />
    </details>
  );
}

export function Sheet(props: Props) {
  const { turn, canChoose, canRetry, onChoose, onRetry } = props;
  const titleId = `question-${turn.id}`;
  const { clarification } = turn;
  const running = turn.phase === "running";

  return (
    <article className={styles.turn} aria-labelledby={titleId} aria-busy={running}>
      <div className={styles.asked}>
        <h2 id={titleId} className={styles.bubble}>
          {turn.question}
        </h2>
      </div>

      <div className={styles.panel}>
        <div className={styles.panelHead}>
          <span className={styles.agent}>
            <span className={styles.agentIcon}>
              <Database size={15} />
            </span>
            {turn.example ? "Answered in advance" : "Agent"}
          </span>
          {turn.phase === "done" && <Effort turn={turn} />}
        </div>

        {running && <Working steps={turn.steps} />}

        {clarification && (
          <section className={styles.clarify} aria-label="The agent asks which meaning you want">
            <p className={styles.clarifyQuestion}>{clarification.question}</p>
            {turn.choice ? (
              <p className={styles.chosen}>
                You chose <strong>{turn.choice}</strong>.
              </p>
            ) : canChoose ? (
              <div className={styles.choices}>
                {clarification.choices.map((choice) => (
                  <button key={choice} type="button" className={styles.choice} onClick={() => onChoose(choice)}>
                    {choice}
                  </button>
                ))}
              </div>
            ) : (
              <p className={styles.chosen}>This question was left without a choice.</p>
            )}
          </section>
        )}

        {turn.phase === "error" && (
          <div className={styles.error} role="alert">
            <p>{turn.error}</p>
            {canRetry && (
              <button type="button" className={styles.retry} onClick={onRetry}>
                Ask again
              </button>
            )}
          </div>
        )}

        {turn.answer && (
          <AnswerView
            answer={turn.answer}
            idBase={turn.id}
            followUps={props.followUps}
            onFollowUp={props.onFollowUp}
          />
        )}
      </div>

      <p className="visually-hidden" aria-live="polite">
        {announcement(turn)}
      </p>
    </article>
  );
}
