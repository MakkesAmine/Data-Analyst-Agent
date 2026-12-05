// Read a text/event-stream response. EventSource only sends GET requests, and the API
// streams the answer to a POST, so the stream is read from fetch().

import type { StreamEvent } from "./types";

export type RawEvent = { event: string; data: string };

function parseBlock(block: string): RawEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue; // a comment, such as a keep-alive ping
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  return data.length ? { event, data: data.join("\n") } : null;
}

/** Cuts the text into events; a partial event waits for the next chunk. */
export class EventStreamParser {
  private buffer = "";

  push(chunk: string): RawEvent[] {
    let text = this.buffer + chunk;
    // A chunk may end between the CR and the LF of one line end: keep that CR for later.
    const held = text.endsWith("\r") ? "\r" : "";
    if (held) text = text.slice(0, -1);
    const blocks = text.replace(/\r\n?/g, "\n").split("\n\n");
    this.buffer = blocks.pop() + held;
    return blocks.map(parseBlock).filter((event): event is RawEvent => event !== null);
  }
}

export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<RawEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new EventStreamParser();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      yield* parser.push(decoder.decode(value, { stream: true }));
    }
    yield* parser.push(decoder.decode() + "\n\n");
  } finally {
    reader.releaseLock();
  }
}

const TYPES = new Set(["start", "step", "clarification", "error"]);

export function toStreamEvent(raw: RawEvent): StreamEvent | null {
  const data = JSON.parse(raw.data);
  if (raw.event === "answer") return { type: "answer", answer: data };
  if (TYPES.has(raw.event)) return { type: raw.event, ...data } as StreamEvent;
  return null;
}
