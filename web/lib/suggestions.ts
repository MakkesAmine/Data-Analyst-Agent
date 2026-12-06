// Follow-ups that fit the answer just given. They fill the question box: the visitor can
// change them before asking. The questions to start from come from the API (dataset.json).

import type { Answer } from "./types";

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
