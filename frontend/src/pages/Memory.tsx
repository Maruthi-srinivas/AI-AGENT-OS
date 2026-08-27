import { useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import styles from "../styles/pages.module.css";

type Memory = { id: string; kind: string; content: string };

export function MemoryPage() {
  const [items, setItems] = useState<Memory[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      const res = await api("/memory");
      const body = await res.json().catch(() => []);
      if (!res.ok) {
        setError(errorMessage(body, "Could not load memory"));
        setItems([]);
        return;
      }
      setItems(body as Memory[]);
    })();
  }, []);

  return (
    <section className={styles.panel}>
      <h1>Memory</h1>
      {error ? <p className={styles.error}>{error}</p> : null}
      {items === null ? <p className={styles.status}>Loading…</p> : null}
      {items && items.length === 0 ? <p className={styles.empty}>No memories yet.</p> : null}
      {items && items.length > 0 ? (
        <ul className={styles.list} data-testid="memory-list">
          {items.map((item) => (
            <li key={item.id}>
              <strong>{item.kind}</strong> {item.content}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
