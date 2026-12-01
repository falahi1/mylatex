const WINDOW_ID_KEY = "studio.windowId";

// window.open copies sessionStorage: a window opened from another gets an id of its own (as stores/session.ts does).
if (window.opener || new URLSearchParams(window.location.search).has("project")) sessionStorage.removeItem(WINDOW_ID_KEY);

/** This browser window's id for the agent bridge (the event socket and the backend's window list); it survives a reload. */
export function windowId(): string {
  let id = sessionStorage.getItem(WINDOW_ID_KEY);
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem(WINDOW_ID_KEY, id);
  }
  return id;
}
