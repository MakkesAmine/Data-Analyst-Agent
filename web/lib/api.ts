// Calls to the API (agent_api/api.py). A question's answer streams as server-sent events.

import { readEvents, toStreamEvent } from "./sse";
import type { Example, Schema, StreamEvent } from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

const UNREACHABLE = "The API cannot be reached. Check that it is running, then try again.";
const INVALID = "Write a question of 1 to 500 characters.";
const CUT = "The answer stopped before the end. Try again.";

export class ApiError extends Error {
  constructor(
    readonly status: number, // 0 when no answer came back
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function refusal(response: Response): Promise<string> {
  if (response.status === 422) return INVALID;
  try {
    const { detail } = await response.json();
    if (typeof detail === "string") return detail;
  } catch {
    // not JSON: fall through to the generic message
  }
  return `The API refused the request (status ${response.status}).`;
}

type Options = { fetcher?: typeof fetch; base?: string; signal?: AbortSignal };

const OUTCOMES = new Set(["answer", "clarification", "error"]);

/** Posts a question or a choice and calls onEvent for each event, until the outcome. */
export async function streamTurn(
  path: "/api/ask" | "/api/clarify",
  body: Record<string, unknown>,
  onEvent: (event: StreamEvent) => void,
  { fetcher = fetch, base = API_URL, signal }: Options = {},
): Promise<void> {
  let response: Response;
  try {
    response = await fetcher(`${base}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ApiError(0, UNREACHABLE);
  }
  if (!response.ok || !response.body) throw new ApiError(response.status, await refusal(response));

  let ended = false;
  for await (const raw of readEvents(response.body)) {
    const event = toStreamEvent(raw);
    if (event === null) continue;
    ended ||= OUTCOMES.has(event.type);
    onEvent(event);
  }
  if (!ended) throw new ApiError(0, CUT);
}

/** The tables and columns, read on the server when the page is rendered. */
export async function getSchema(base = process.env.API_URL ?? API_URL): Promise<Schema | null> {
  try {
    const response = await fetch(`${base}/api/schema`, { cache: "no-store" });
    return response.ok ? ((await response.json()) as Schema) : null;
  } catch {
    return null; // the page explains that the API is not running
  }
}

/** The examples answered in advance, read on the server when the page is rendered. */
export async function getExamples(base = process.env.API_URL ?? API_URL): Promise<Example[]> {
  try {
    const response = await fetch(`${base}/api/examples`, { cache: "no-store" });
    return response.ok ? ((await response.json()) as Example[]) : [];
  } catch {
    return [];
  }
}

export type Quota = { remaining: number | null; limit: number | null };

/** Read from the browser: the free questions count per visitor's address. */
export async function getQuota(base = API_URL): Promise<Quota | null> {
  try {
    const response = await fetch(`${base}/api/quota`, { cache: "no-store" });
    return response.ok ? ((await response.json()) as Quota) : null;
  } catch {
    return null;
  }
}
