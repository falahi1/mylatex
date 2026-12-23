import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { events } from "../../api/events";
import type { TreeOut } from "../../api/types";
import { useConnection } from "../../stores/connection";

/** Every file path below `node`, in tree order (folders and links are skipped). */
export function filesOf(node: TreeOut["root"] | null): string[] {
  if (!node) return [];
  return (node.children ?? []).flatMap((c) => (c.kind === "dir" ? filesOf(c) : c.kind === "file" ? [c.path] : []));
}

/**
 * The project's file tree. It reloads when the backend says the tree changed, and when the connection comes
 * back, because events that were sent while the socket was down are not replayed.
 */
export function useTree(projectId: string) {
  const [tree, setTree] = useState<TreeOut | null>(null);
  const [error, setError] = useState(false);
  const request = useRef(0);
  const latest = useRef(Promise.resolve());

  /** Resolves once the tree is in; if a newer reading overtook this one, once that one is. */
  const reload = useCallback(() => {
    const mine = ++request.current;
    const read = async () => {
      try {
        const t = await api.get<TreeOut>(`/projects/${projectId}/tree`);
        if (mine !== request.current) return latest.current;
        setTree(t);
        setError(false);
      } catch {
        if (mine !== request.current) return latest.current;
        setError(true);
      }
    };
    return (latest.current = read());
  }, [projectId]);

  useEffect(() => {
    setTree(null);
    void reload();
    const off = events.subscribe("file.tree_changed", (e) => {
      if (e.project_id === projectId) void reload();
    });
    const offConnection = useConnection.subscribe((s, prev) => {
      if (s.state === "connected" && prev.state !== "connected") void reload();
    });
    return () => {
      off();
      offConnection();
      request.current++;
      latest.current = Promise.resolve();
    };
  }, [projectId, reload]);

  return { tree, error, reload };
}
