import { FormEvent, useState } from "react";
import { api, errorMessage, readSse } from "../api/client";
import styles from "../styles/pages.module.css";

export function ChatPage() {
  const [log, setLog] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [pendingRunId, setPendingRunId] = useState<string | null>(null);
  const [hitlTool, setHitlTool] = useState("");

  function append(line: string) {
    setLog((prev) => `${prev}${line}\n`);
  }

  async function stream(runId: string, ignorePending = false) {
    await readSse(`/runs/${runId}/events`, (item) => {
      const payload = item.data;
      if (item.event === "node.plan") append(`plan: ${String(payload.text || "")}`);
      if (item.event === "node.critic") {
        append(
          `critic: ${payload.accept ? "accept" : "reject"} r${payload.revision ?? ""} ${String(payload.notes || "")}`,
        );
      }
      if (item.event === "limit.exceeded") append(`limit: ${String(payload.reason || "")}`);
      if (item.event === "rag.retrieved") append(`rag: ${JSON.stringify(payload)}`);
      if (item.event === "tool.result") append(`tool: ${String(payload.result || payload.error || "")}`);
      if (item.event === "tool.denied") append(`tool denied: ${String(payload.tool || "")}`);
      if (item.event === "token.delta") append(String(payload.text || ""));
      if (item.event === "node.generate" && payload.text) append(String(payload.text));
      if ((item.event === "tool.pending" || item.event === "run.awaiting_approval") && !ignorePending) {
        setPendingRunId(runId);
        setHitlTool(String(payload.tool || "tool"));
        setStatus("awaiting approval");
        return true;
      }
      if (item.event === "run.completed") {
        setPendingRunId(null);
        setStatus("done");
        if (payload.answer) append(String(payload.answer));
        return true;
      }
      if (item.event === "run.failed") {
        setStatus(`failed: ${String(payload.reason || payload.error || "")}`);
        return true;
      }
      return false;
    });
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const content = String(new FormData(form).get("content") || "");
    setError("");
    setStatus("running…");
    append(`you: ${content}`);
    const res = await api("/chat", {
      method: "POST",
      json: { content, conversation_id: conversationId },
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Chat failed"));
      setStatus("");
      return;
    }
    setConversationId(body.conversation_id);
    form.reset();
    await stream(body.run_id);
  }

  async function sendApproval(approve: boolean) {
    if (!pendingRunId) return;
    const runId = pendingRunId;
    setPendingRunId(null);
    setStatus(approve ? "approved…" : "denied…");
    const res = await api(`/runs/${runId}/approvals`, { method: "POST", json: { approve } });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Approval failed"));
      setPendingRunId(runId);
      return;
    }
    await stream(runId, true);
  }

  return (
    <section className={styles.panel}>
      <h1>Chat</h1>
      <div className={styles.log} data-testid="chat-log">
        {log || "Messages will stream here."}
      </div>
      {pendingRunId ? (
        <div className={styles.row} data-testid="hitl">
          <p className={styles.status}>Approve tool {hitlTool}?</p>
          <button type="button" onClick={() => void sendApproval(true)}>
            Approve
          </button>
          <button className={styles.secondary} type="button" onClick={() => void sendApproval(false)}>
            Deny
          </button>
        </div>
      ) : null}
      <form onSubmit={(e) => void onSubmit(e)}>
        <label htmlFor="chat-input">Message</label>
        <textarea id="chat-input" name="content" required data-testid="chat-input" placeholder="Ask the agent…" />
        <button type="submit" data-testid="chat-send">
          Send
        </button>
      </form>
      {status ? (
        <p className={styles.status} data-testid="chat-status">
          {status}
        </p>
      ) : null}
      {error ? <p className={styles.error}>{error}</p> : null}
    </section>
  );
}
