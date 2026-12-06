// The id this browser sends with every request, so that the API counts its free questions apart
// from the other visitors'. It lives in localStorage: clearing the site's data makes a new one.

export const VISITOR_ID_PATTERN = /^[A-Za-z0-9-]{8,64}$/;
export const VISITOR_HEADER = "X-Visitor-Id";

const STORAGE_KEY = "visitor-id";

type Store = Pick<Storage, "getItem" | "setItem">;

let pageId: string | null = null; // the id of this page, when the storage cannot be used

/** A random id; crypto.randomUUID only exists on https pages and on localhost. */
export function randomId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function browserStorage(): Store | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null; // some browsers refuse the storage in private mode
  }
}

/** This browser's id: made once, then read back from the storage. */
export function visitorId(storage: Store | null = browserStorage(), make = randomId): string {
  try {
    if (storage) {
      const stored = storage.getItem(STORAGE_KEY);
      if (stored !== null && VISITOR_ID_PATTERN.test(stored)) return stored;
      const id = make();
      storage.setItem(STORAGE_KEY, id);
      return id;
    }
  } catch {
    // the storage is blocked: fall back to an id that lasts as long as the page
  }
  pageId ??= make();
  return pageId;
}
