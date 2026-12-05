import { describe, expect, it } from "vitest";
import { initialState, reduce } from "./conversation";
import type { Answer, StreamEvent } from "./types";

const answer = { status: "answered", question: "q", explanation: "ok" } as Answer;

describe("conversation", () => {
  it("keeps the questions in the order they were asked and fills each as events arrive", () => {
    let state = reduce(initialState, { type: "ask", id: "a", question: "First?" });
    state = reduce(state, { type: "ask", id: "b", question: "Second?" });
    expect(state.turns.map((turn) => turn.question)).toEqual(["First?", "Second?"]);

    state = reduce(state, { type: "event", id: "b", event: { type: "start", thread_id: "t1", remaining: 2 } });
    state = reduce(state, { type: "event", id: "b", event: { type: "step", step: "understand", seconds: 1 } });
    state = reduce(state, { type: "event", id: "b", event: { type: "answer", answer } });
    expect(state.threadId).toBe("t1");
    expect(state.remaining).toBe(2);
    const turn = state.turns[1];
    expect(turn.phase).toBe("done");
    expect(turn.steps).toEqual([{ step: "understand", seconds: 1 }]);
    expect(turn.answer).toBe(answer);
    expect(state.turns[0].phase).toBe("running");
  });

  it("pauses on a clarification and resumes with the choice", () => {
    let state = reduce(initialState, { type: "ask", id: "a", question: "Best states?" });
    const clarification: StreamEvent = { type: "clarification", question: "By what?", choices: ["x", "y"] };
    state = reduce(state, { type: "event", id: "a", event: clarification });
    expect(state.turns[0].phase).toBe("clarifying");
    state = reduce(state, { type: "choose", id: "a", choice: "y" });
    expect(state.turns[0]).toMatchObject({ phase: "running", choice: "y" });
    expect(state.turns[0].clarification?.question).toBe("By what?");
  });

  it("keeps an error on its question, and a new conversation forgets the thread", () => {
    let state = reduce(initialState, { type: "ask", id: "a", question: "Q?" });
    state = reduce(state, { type: "event", id: "a", event: { type: "start", thread_id: "t", remaining: null } });
    state = reduce(state, { type: "failed", id: "a", message: "The model is unavailable." });
    expect(state.turns[0]).toMatchObject({ phase: "error", error: "The model is unavailable." });
    state = reduce(state, { type: "reset" });
    expect(state.threadId).toBeNull();
    expect(state.turns).toEqual([]);
  });
  it("shows an example answered in advance without touching the conversation", () => {
    let state = reduce(initialState, { type: "event", id: "x", event: { type: "start", thread_id: "t", remaining: 1 } });
    const steps = [{ step: "understand", seconds: 0.7 }];
    state = reduce(state, { type: "example", id: "e", example: { question: "Top states?", steps, answer } });
    expect(state.turns[0]).toMatchObject({ id: "e", question: "Top states?", phase: "done", example: true });
    expect(state.turns[0].steps).toEqual(steps);
    expect(state.turns[0].answer).toBe(answer);
    expect([state.threadId, state.remaining]).toEqual(["t", 1]);
  });
  it("takes the visitor's remaining questions read when the page opens", () => {
    const state = reduce(initialState, { type: "quota", remaining: 3 });
    expect(state.remaining).toBe(3);
    expect(reduce(state, { type: "reset" }).remaining).toBe(3);
  });
});
