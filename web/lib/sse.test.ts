import { describe, expect, it } from "vitest";
import { EventStreamParser, readEvents, toStreamEvent } from "./sse";

describe("EventStreamParser", () => {
  it("reads events split across chunks, with CRLF line ends", () => {
    const parser = new EventStreamParser();
    expect(parser.push('event: step\r\ndata: {"step":"understand",')).toEqual([]);
    expect(parser.push('"seconds":1.2}\r')).toEqual([]);
    expect(parser.push("\n\r\nevent: start\r\ndata: {}\r\n\r\n")).toEqual([
      { event: "step", data: '{"step":"understand","seconds":1.2}' },
      { event: "start", data: "{}" },
    ]);
  });

  it("skips comments and joins data lines", () => {
    const parser = new EventStreamParser();
    const text = ": ping\n\ndata: one\ndata:two\n\n";
    expect(parser.push(text)).toEqual([{ event: "message", data: "one\ntwo" }]);
  });
});

describe("readEvents", () => {
  it("decodes a byte stream, even with a character cut in two", async () => {
    const bytes = new TextEncoder().encode('event: error\ndata: {"message":"État"}\n\n');
    const cut = bytes.indexOf(0xc3) + 1; // inside the two bytes of "É"
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, cut));
        controller.enqueue(bytes.slice(cut));
        controller.close();
      },
    });
    const events = [];
    for await (const event of readEvents(body)) events.push(event);
    expect(events).toEqual([{ event: "error", data: '{"message":"État"}' }]);
  });
});

describe("toStreamEvent", () => {
  it("turns each server event into a typed event", () => {
    expect(toStreamEvent({ event: "start", data: '{"thread_id":"t","remaining":2}' })).toEqual({
      type: "start",
      thread_id: "t",
      remaining: 2,
    });
    expect(toStreamEvent({ event: "answer", data: '{"status":"answered"}' })).toEqual({
      type: "answer",
      answer: { status: "answered" },
    });
    expect(toStreamEvent({ event: "unknown", data: "{}" })).toBeNull();
  });
});
