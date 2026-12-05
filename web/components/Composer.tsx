"use client";

// The question box, docked at the bottom of the conversation: it grows with the question,
// sends with Enter, and says how many free questions are left.

import type { FormEvent, KeyboardEvent, RefObject } from "react";
import { ArrowUp, Restart } from "./icons";
import styles from "./Composer.module.css";

const MAX_CHARS = 500; // the API's limit (QUESTION_MAX_CHARS)

type Props = {
  draft: string;
  fieldRef: RefObject<HTMLTextAreaElement | null>;
  busy: boolean;
  offline: boolean;
  following: boolean; // a conversation is open: the next question may refer to it
  remaining: number | null; // null: no limit
  limit: number | null;
  onDraft: (text: string) => void;
  onAsk: (question: string) => void;
  onReset: () => void;
};

function quotaText(remaining: number | null, limit: number | null): string {
  if (remaining === null) return "";
  if (remaining === 0) return "No free question left today";
  const of = limit === null ? "" : ` of ${limit}`;
  return `${remaining}${of} free question${remaining === 1 ? "" : "s"} left today`;
}

export function Composer({ fieldRef, ...props }: Props) {
  const { draft, busy, offline, following, remaining, limit } = props;
  const question = draft.trim();
  const canAsk = question.length > 0 && !busy && !offline && remaining !== 0;
  const left = MAX_CHARS - draft.length;
  const quota = quotaText(remaining, limit);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!canAsk) return;
    props.onAsk(question);
    props.onDraft("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form className={styles.composer} onSubmit={submit} aria-label="Question">
      <label htmlFor="question" className="visually-hidden">
        {following ? "Ask a follow-up question" : "Your question"}
      </label>
      <div className={styles.box} data-busy={busy || undefined}>
        <textarea
          id="question"
          ref={fieldRef}
          name="question"
          className={styles.field}
          rows={1}
          maxLength={MAX_CHARS}
          value={draft}
          onChange={(event) => props.onDraft(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={following ? "Ask a follow-up question" : "Ask a question about the Olist data"}
          aria-describedby="question-help"
          autoComplete="off"
          spellCheck
        />
        <div className={styles.bar}>
          <p id="question-help" className={styles.help}>
            English or French. Enter to ask, Shift and Enter for a new line.
            {left <= 100 && <span className={styles.left}> {left} characters left.</span>}
          </p>
          <div className={styles.actions}>
            {following && (
              <button type="button" className={styles.reset} onClick={props.onReset} disabled={busy}>
                <Restart size={16} />
                New conversation
              </button>
            )}
            <button type="submit" className={styles.ask} disabled={!canAsk} aria-label={busy ? "Answering" : "Ask"}>
              {busy ? <span className={styles.spinner} aria-hidden="true" /> : <ArrowUp size={20} />}
            </button>
          </div>
        </div>
      </div>
      {quota && (
        <p className={styles.quota} aria-live="polite" data-empty={remaining === 0 || undefined}>
          {quota}
        </p>
      )}
    </form>
  );
}
