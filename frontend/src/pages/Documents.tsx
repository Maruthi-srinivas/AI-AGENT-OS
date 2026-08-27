import { FormEvent, useEffect, useState } from "react";
import { api, errorMessage } from "../api/client";
import styles from "../styles/pages.module.css";

type Doc = { id: string; filename: string; status: string; error?: string | null };

export function DocumentsPage() {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  async function load() {
    const res = await api("/documents");
    const body = await res.json().catch(() => []);
    if (!res.ok) {
      setError(errorMessage(body, "Could not list documents"));
      setDocs([]);
      return;
    }
    setDocs(body as Doc[]);
  }

  useEffect(() => {
    void load();
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = (event.currentTarget.elements.namedItem("file") as HTMLInputElement)?.files?.[0];
    if (!file) return;
    setError("");
    setStatus("uploading…");
    const data = new FormData();
    data.append("file", file);
    const res = await api("/documents/upload", { method: "POST", body: data });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Upload failed"));
      setStatus("");
      return;
    }
    setStatus(`${body.filename || file.name} → ${body.status || "pending"}`);
    event.currentTarget.reset();
    await load();
  }

  return (
    <section className={styles.panel}>
      <h1>Documents</h1>
      <form onSubmit={(e) => void onSubmit(e)}>
        <label htmlFor="document-file">Upload PDF</label>
        <input id="document-file" name="file" type="file" accept=".pdf,.txt,application/pdf,text/plain" required data-testid="document-file" />
        <button type="submit" data-testid="document-upload">
          Upload
        </button>
      </form>
      {status ? <p className={styles.status}>{status}</p> : null}
      {error ? <p className={styles.error}>{error}</p> : null}
      {docs === null ? <p className={styles.status}>Loading…</p> : null}
      {docs && docs.length === 0 ? <p className={styles.empty}>No documents uploaded.</p> : null}
      {docs && docs.length > 0 ? (
        <ul className={styles.list} data-testid="document-list">
          {docs.map((doc) => (
            <li key={doc.id}>
              {doc.filename} — {doc.status}
              {doc.error ? ` (${doc.error})` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
