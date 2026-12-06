import { afterEach, describe, expect, it, vi } from "vitest";
import { VISITOR_ID_PATTERN, randomId, visitorId } from "./visitor";

function memory(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (key: string) => data[key] ?? null,
    setItem: (key: string, value: string) => {
      data[key] = value;
    },
  };
}

const unusable = {
  getItem: () => {
    throw new Error("storage is blocked");
  },
  setItem: () => {
    throw new Error("storage is blocked");
  },
};

describe("visitorId", () => {
  it("makes an id the first time and keeps it for the next visits", () => {
    const storage = memory();
    const first = visitorId(storage, () => "made-first-0001");
    const later = visitorId(storage, () => {
      throw new Error("a new id must not be made");
    });
    expect(first).toBe("made-first-0001");
    expect(later).toBe(first);
    expect(Object.values(storage.data)).toEqual(["made-first-0001"]);
  });

  it("makes an id the API accepts", () => {
    expect(visitorId(memory())).toMatch(VISITOR_ID_PATTERN);
  });

  it("replaces a stored value that is not a valid id", () => {
    const storage = memory({ "visitor-id": "x" });
    expect(visitorId(storage, () => "made-second-0002")).toBe("made-second-0002");
  });

  it("keeps one id for the whole page when the storage is blocked", () => {
    const first = visitorId(unusable);
    expect(first).toMatch(VISITOR_ID_PATTERN);
    expect(visitorId(unusable)).toBe(first);
  });
});

describe("randomId", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("still makes an id on a page without crypto.randomUUID (plain http)", () => {
    vi.stubGlobal("crypto", {
      getRandomValues: (bytes: Uint8Array) => bytes.fill(171),
    });
    const id = randomId();
    expect(id).toBe("ab".repeat(16));
    expect(id).toMatch(VISITOR_ID_PATTERN);
  });
});
