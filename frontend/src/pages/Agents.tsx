import { FormEvent, useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import styles from "../styles/pages.module.css";

const NODE_KEYS = ["memory", "rag", "tools", "critic"] as const;
const TOOL_KEYS = ["fs.list", "github.get_file", "fs.write"] as const;

type AgentConfig = {
  nodes: Record<string, boolean>;
  tools: string[];
  limits: Record<string, number>;
};

export function AgentsPage() {
  const [config, setConfig] = useState<AgentConfig | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  async function load() {
    setError("");
    const res = await api("/agent");
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Could not load agent"));
      return;
    }
    setConfig(body as AgentConfig);
  }

  useEffect(() => {
    void load();
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!config) return;
    setError("");
    setStatus("saving…");
    const res = await api("/agent", { method: "PUT", json: config });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Save failed"));
      setStatus("");
      return;
    }
    setConfig(body as AgentConfig);
    setStatus("saved");
  }

  if (!config && !error) return <p className={styles.status}>Loading agent…</p>;
  if (!config) return <p className={styles.error}>{error}</p>;

  return (
    <section className={styles.panel}>
      <h1>Default agent</h1>
      <p className={styles.status}>One agent per account. Saving this is how you create/configure it.</p>
      <form onSubmit={(e) => void onSubmit(e)}>
        <strong>Nodes</strong>
        {NODE_KEYS.map((key) => (
          <label key={key} className={styles.check}>
            <input
              type="checkbox"
              checked={Boolean(config.nodes[key])}
              onChange={(e) =>
                setConfig({ ...config, nodes: { ...config.nodes, [key]: e.target.checked } })
              }
            />
            {key}
          </label>
        ))}
        <strong>Tools</strong>
        {TOOL_KEYS.map((tool) => (
          <label key={tool} className={styles.check}>
            <input
              type="checkbox"
              checked={config.tools.includes(tool)}
              onChange={(e) => {
                const tools = e.target.checked
                  ? [...config.tools, tool]
                  : config.tools.filter((item) => item !== tool);
                setConfig({ ...config, tools });
              }}
            />
            {tool}
          </label>
        ))}
        <strong>Limits</strong>
        {Object.entries(config.limits).map(([key, value]) => (
          <label key={key}>
            {key}
            <input
              type="number"
              value={value}
              onChange={(e) =>
                setConfig({
                  ...config,
                  limits: { ...config.limits, [key]: Number(e.target.value) },
                })
              }
            />
          </label>
        ))}
        <button type="submit" data-testid="agent-save">
          Save agent
        </button>
      </form>
      {status ? <p className={styles.status}>{status}</p> : null}
      {error ? <p className={styles.error}>{error}</p> : null}
    </section>
  );
}
