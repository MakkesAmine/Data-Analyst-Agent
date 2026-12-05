// The state of the page: one turn per question, in the order asked, and the conversation thread
// that follow-up questions and clarifications continue.

import type { Answer, Clarification, Example, StepDone, StreamEvent } from "./types";

export type Turn = {
  id: string;
  question: string;
  phase: "running" | "clarifying" | "done" | "error";
  steps: StepDone[];
  clarification?: Clarification;
  choice?: string;
  answer?: Answer;
  error?: string;
  example?: true; // answered in advance: no model call, outside the conversation
};

export type State = { turns: Turn[]; threadId: string | null; remaining: number | null };

export type Action =
  | { type: "ask"; id: string; question: string }
  | { type: "event"; id: string; event: StreamEvent }
  | { type: "example"; id: string; example: Example }
  | { type: "choose"; id: string; choice: string }
  | { type: "failed"; id: string; message: string }
  | { type: "quota"; remaining: number | null }
  | { type: "reset" };

export const initialState: State = { turns: [], threadId: null, remaining: null };

function update(state: State, id: string, change: (turn: Turn) => Partial<Turn>): State {
  return {
    ...state,
    turns: state.turns.map((turn) => (turn.id === id ? { ...turn, ...change(turn) } : turn)),
  };
}

function onEvent(state: State, id: string, event: StreamEvent): State {
  switch (event.type) {
    case "start":
      return { ...state, threadId: event.thread_id, remaining: event.remaining };
    case "step":
      return update(state, id, (turn) => ({
        steps: [...turn.steps, { step: event.step, seconds: event.seconds }],
      }));
    case "clarification":
      return update(state, id, () => ({
        phase: "clarifying",
        clarification: { question: event.question, choices: event.choices },
      }));
    case "answer":
      return update(state, id, () => ({ phase: "done", answer: event.answer }));
    case "error":
      return update(state, id, () => ({ phase: "error", error: event.message }));
  }
}

export function reduce(state: State, action: Action): State {
  switch (action.type) {
    case "ask": {
      const turn: Turn = { id: action.id, question: action.question, phase: "running", steps: [] };
      return { ...state, turns: [...state.turns, turn] };
    }
    case "example": {
      const { question, steps, answer } = action.example;
      const turn: Turn = { id: action.id, question, phase: "done", steps, answer, example: true };
      return { ...state, turns: [...state.turns, turn] };
    }
    case "event":
      return onEvent(state, action.id, action.event);
    case "choose":
      return update(state, action.id, () => ({ phase: "running", choice: action.choice }));
    case "failed":
      return update(state, action.id, () => ({ phase: "error", error: action.message }));
    case "quota":
      return { ...state, remaining: action.remaining };
    case "reset":
      return { ...initialState, remaining: state.remaining };
  }
}
