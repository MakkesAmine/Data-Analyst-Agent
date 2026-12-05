// Questions to start from, and follow-ups that fit the answer just given. They fill the
// question box: the visitor can change them before asking.

import type { Answer } from "./types";

export type Theme = { title: string; questions: string[] };

export const STARTERS: Theme[] = [
  {
    title: "Sales",
    questions: [
      "Which 10 product categories bring in the most revenue?",
      "Combien de commandes ont été passées chaque mois en 2017 ?",
    ],
  },
  {
    title: "Customers",
    questions: [
      "Which 5 states have the most customers?",
      "Quelles sont les 10 villes qui comptent le plus de clients ?",
    ],
  },
  {
    title: "Delivery",
    questions: [
      "What is the average delivery time in days for each state?",
      "Quelle part des commandes a été livrée après la date prévue ?",
    ],
  },
  {
    title: "Reviews and payments",
    questions: [
      "What is the average review score for each payment type?",
      "Comment les paiements se répartissent-ils entre les modes de paiement ?",
    ],
  },
];

const TEXTS = {
  en: { top: "Keep only the top 10.", share: "What share of the total is each one?", peak: "Which period was the highest?" },
  fr: {
    top: "Garde seulement les 10 premiers.",
    share: "Quelle part du total représente chacun ?",
    peak: "Quelle période a été la plus haute ?",
  },
};

/** At most two follow-ups that make sense for this answer, in its language. */
export function followUps(answer: Answer): string[] {
  if (answer.status !== "answered") return [];
  const texts = TEXTS[answer.language ?? "en"];
  const found: string[] = [];
  const kind = answer.chart?.kind;
  if (kind === "line") found.push(texts.peak);
  if (kind === "bar" && answer.rows.length <= 10) found.push(texts.share);
  if (answer.rows.length > 10 && kind !== "line") found.push(texts.top);
  return found.slice(0, 2);
}
