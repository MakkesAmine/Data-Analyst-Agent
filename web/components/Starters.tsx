"use client";

// Before the first question: questions to start from, by theme, and the examples answered
// in advance. A question goes into the box; an example opens at once.

import type { ComponentType, CSSProperties } from "react";
import { STARTERS } from "@/lib/suggestions";
import type { Example } from "@/lib/types";
import { Bars, FollowUp, People, Star, Truck } from "./icons";
import styles from "./Starters.module.css";

const THEME_ICONS: Record<string, ComponentType<{ size?: number }>> = {
  Sales: Bars,
  Customers: People,
  Delivery: Truck,
  "Reviews and payments": Star,
};

type Props = {
  examples: Example[];
  onSuggest: (question: string) => void;
  onExample: (example: Example) => void;
};

export function Starters({ examples, onSuggest, onExample }: Props) {
  return (
    <section className={styles.starters} aria-labelledby="starters-title">
      <h2 id="starters-title" className={styles.title}>
        Start from a question
      </h2>
      <p className={styles.note}>It goes into the box below: ask it as it is, or change it first.</p>
      <div className={styles.grid}>
        {STARTERS.map((theme, index) => {
          const ThemeIcon = THEME_ICONS[theme.title] ?? Bars;
          return (
            <section
              key={theme.title}
              className={styles.card}
              style={{ "--index": index } as CSSProperties}
              aria-label={theme.title}
            >
              <h3 className={styles.cardTitle}>
                <span className={styles.icon}>
                  <ThemeIcon size={18} />
                </span>
                {theme.title}
              </h3>
              <ul className={styles.list}>
                {theme.questions.map((question) => (
                  <li key={question}>
                    <button type="button" className={styles.question} onClick={() => onSuggest(question)}>
                      <span>{question}</span>
                      <FollowUp size={16} className={styles.go} />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>

      {examples.length > 0 && (
        <div className={styles.examples}>
          <h2 className={styles.title}>Answered in advance</h2>
          <p className={styles.note}>These open at once and use none of your free questions.</p>
          <ul className={styles.exampleList}>
            {examples.map((example) => (
              <li key={example.question}>
                <button type="button" className={styles.example} onClick={() => onExample(example)}>
                  {example.question}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
