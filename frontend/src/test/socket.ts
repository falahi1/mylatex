import { vi } from "vitest";
import { events } from "../api/events";

export class MockSocket {
  static instances: MockSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    MockSocket.instances.push(this);
  }
  close() {}
}

let seq = 0;

/** Connects the app's event socket to a fake one; `emit` delivers an event as if the backend sent it. Undo with events.disconnect(). */
export function fakeEvents() {
  MockSocket.instances = [];
  vi.stubGlobal("WebSocket", MockSocket);
  events.connect();
  const socket = MockSocket.instances[0];
  socket.onopen!();
  return {
    socket,
    emit: (type: string, payload: Record<string, unknown>) =>
      socket.onmessage!({ data: JSON.stringify({ type, ts: "t", seq: ++seq, ...payload }) }),
  };
}
