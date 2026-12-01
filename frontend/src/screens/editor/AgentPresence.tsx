import { useEffect, useState } from "react";
import { colourOf, useAgent } from "../../agent/store";
import { nameOf } from "../../stores/editorShared";
import styles from "./Tabs.module.css";

/** Spec 6.5: the label goes this long after the agent's last activity. */
export const PRESENCE_MS = 5000;

/** "Claude is editing results.tex, line 41" in the tab bar, in the agent's colour, while an agent works. */
export function AgentPresence() {
  const presence = useAgent((s) => s.presence);
  const [, setNow] = useState(0);
  const left = presence ? presence.at + PRESENCE_MS - Date.now() : 0;

  useEffect(() => {
    if (left <= 0) return;
    const t = setTimeout(() => setNow(Date.now()), left);
    return () => clearTimeout(t);
  }, [presence, left]);

  return (
    <p className={styles.presence} role="status">
      {presence && left > 0 && (
        <span style={{ color: colourOf(presence.colour) }}>
          <span translate="no">{presence.label}</span> is editing {nameOf(presence.path)}, line {presence.line}
        </span>
      )}
    </p>
  );
}
