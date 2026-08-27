import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { setSession } from "../auth/session";
import layout from "../styles/layout.module.css";
import styles from "../styles/pages.module.css";

export function RegisterPage() {
  const navigate = useNavigate();
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const data = new FormData(event.currentTarget);
    const email = String(data.get("email") || "");
    const res = await api("/auth/register", {
      method: "POST",
      json: { email, password: String(data.get("password") || "") },
      retry: false,
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Register failed"));
      return;
    }
    setSession(body.access_token, email);
    navigate("/");
  }

  return (
    <div className={layout.authShell}>
      <form className={styles.panel} onSubmit={(e) => void onSubmit(e)} style={{ width: "min(420px, 100%)" }}>
        <h1>Register</h1>
        <label htmlFor="register-email">Email</label>
        <input id="register-email" name="email" type="email" required data-testid="register-email" />
        <label htmlFor="register-password">Password (min 8)</label>
        <input
          id="register-password"
          name="password"
          type="password"
          minLength={8}
          required
          data-testid="register-password"
        />
        {error ? <p className={styles.error}>{error}</p> : null}
        <button type="submit" data-testid="register-submit">
          Create account
        </button>
        <p className={styles.status}>
          Already have an account? <Link to="/login">Log in</Link>
        </p>
      </form>
    </div>
  );
}
