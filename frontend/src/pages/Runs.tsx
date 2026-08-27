import { useEffect, useState } from "react";
import { api, errorMessage, readSse } from "../api/client";
import styles from "../styles/pages.module.css";

type Run = {
  id: string;
  status: string;
  conversation_id: string | null;
  input: string | null;
  error: string | null;
  created_at: string | null;
};

export function RunsPage() {
  const [items, setItems] = useState<Run[] | null>(null);
  const [selected, setSelected] = useState<Run | null>(null);
  const [stream, setStream] = useState("");
  const [error, setError] = useState("");

  async function load() {
    const res = await api("/runs");
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Could not list runs"));
      setItems([]);
      return;
    }
    setItems((body.items || []) as Run[]);
  }

  useEffect(() => {
    void load();
  }, []);

  async function openRun(run: Run) {
    setSelected(run);
    setStream("");
    const res = await api(`/runs/${run.id}`);
    const body = (await res.json().catch(() => run)) as Run;
    setSelected(body);
    if (["queued", "running", "awaiting_approval"].includes(body.status)) {
      await readSse(`/runs/${body.id}/events`, (item) => {
        setStream((prev) => `${prev}${item.event} ${JSON.stringify(item.data)}\n`);
        return ["run.completed", "run.failed", "run.awaiting_approval"].includes(item.event);
      });
      await load();
    }
  }

  return (
    <section className={styles.panel}>
      <h1>Run history</h1>
      {error ? <p className={styles.error}>{error}</p> : null}
      {items === null ? <p className={styles.status}>Loading…</p> : null}
      {items && items.length === 0 ? <p className={styles.empty}>No runs yet.</p> : null}
      {items && items.length > 0 ? (
        <ul className={styles.list} data-testid="run-list">
          {items.map((run) => (
            <li key={run.id}>
              <button type="button" onClick={() => void openRun(run)}>
                {run.status} — {(run.input || "").slice(0, 80)}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {selected ? (
        <div>
          <h2>Run {selected.id}</h2>
          <p className={styles.status}>status: {selected.status}</p>
          {selected.input ? <p>input: {selected.input}</p> : null}
          {selected.error ? <p className={styles.error}>{selected.error}</p> : null}
          {stream ? <pre className={styles.log}>{stream}</pre> : null}
        </div>
      ) : null}
    </section>
  );
}
