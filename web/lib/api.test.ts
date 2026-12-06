import { describe, expect, it, vi } from "vitest";
import { ApiError, getQuota, streamTurn } from "./api";
import type { StreamEvent } from "./types";

function streamed(text: string, init: ResponseInit = {}): Response {
  const headers = { "content-type": "text/event-stream", ...init.headers };
  return new Response(text, { status: 200, ...init, headers });
}

describe("streamTurn", () => {
  it("posts the body as JSON and gives each event in order", async () => {
    const body =
      'event: start\ndata: {"thread_id":"t1","remaining":2}\n\n' +
      ": ping\n\n" +
      'event: step\ndata: {"step":"understand","seconds":0.5}\n\n' +
      'event: clarification\ndata: {"question":"Which?","choices":["a","b"]}\n\n';
    const fetcher = vi.fn(async () => streamed(body));
    const seen: StreamEvent[] = [];
    await streamTurn("/api/ask", { question: "Q" }, (event) => seen.push(event), {
      fetcher,
      base: "http://api.test",
      visitor: "visitor-test-0001",
    });
    expect(fetcher).toHaveBeenCalledWith(
      "http://api.test/api/ask",
      expect.objectContaining({
        method: "POST",
        body: '{"question":"Q"}',
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
          "X-Visitor-Id": "visitor-test-0001",
        },
      }),
    );
    expect(seen).toEqual([
      { type: "start", thread_id: "t1", remaining: 2 },
      { type: "step", step: "understand", seconds: 0.5 },
      { type: "clarification", question: "Which?", choices: ["a", "b"] },
    ]);
  });

  it("turns a refused request into an ApiError with the API's message", async () => {
    const refused = new Response('{"detail":"This conversation has expired: ask again."}', {
      status: 404,
      headers: { "content-type": "application/json" },
    });
    const call = streamTurn("/api/clarify", {}, () => {}, { fetcher: async () => refused });
    await expect(call).rejects.toEqual(
      new ApiError(404, "This conversation has expired: ask again."),
    );
  });

  it("explains a refused question without a readable message", async () => {
    const invalid = new Response('{"detail":[{"loc":["body","question"]}]}', { status: 422 });
    const call = streamTurn("/api/ask", {}, () => {}, { fetcher: async () => invalid });
    await expect(call).rejects.toMatchObject({ status: 422, message: expect.stringMatching(/500/) });
  });

  it("says the API is unreachable when the request cannot be sent", async () => {
    const offline = async () => {
      throw new TypeError("fetch failed");
    };
    const call = streamTurn("/api/ask", {}, () => {}, { fetcher: offline });
    await expect(call).rejects.toMatchObject({ status: 0, message: expect.stringMatching(/reach/) });
  });

  it("fails when the stream ends without an outcome", async () => {
    const cut = streamed('event: start\ndata: {"thread_id":"t","remaining":null}\n\n');
    const call = streamTurn("/api/ask", {}, () => {}, { fetcher: async () => cut });
    await expect(call).rejects.toMatchObject({ message: expect.stringMatching(/stopped/) });
  });
});

describe("getQuota", () => {
  it("asks for the free questions of this browser", async () => {
    const fetcher = vi.fn(async () => Response.json({ remaining: 2, limit: 3 }));
    const quota = await getQuota("http://api.test", { fetcher, visitor: "visitor-test-0001" });
    expect(quota).toEqual({ remaining: 2, limit: 3 });
    expect(fetcher).toHaveBeenCalledWith(
      "http://api.test/api/quota",
      expect.objectContaining({ headers: { "X-Visitor-Id": "visitor-test-0001" } }),
    );
  });

  it("gives null when the API does not answer", async () => {
    const offline = async () => {
      throw new TypeError("fetch failed");
    };
    expect(await getQuota("http://api.test", { fetcher: offline, visitor: "visitor-test-0001" })).toBeNull();
  });
});
