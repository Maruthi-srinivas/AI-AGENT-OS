import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import { setSession } from "../auth/session";
import layout from "../styles/layout.module.css";
import styles from "../styles/pages.module.css";

export function LoginPage() {
  const navigate = useNavigate();
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const data = new FormData(event.currentTarget);
    const email = String(data.get("email") || "");
    const res = await api("/auth/login", {
      method: "POST",
      json: { email, password: String(data.get("password") || "") },
      retry: false,
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError(errorMessage(body, "Login failed"));
      return;
    }
    setSession(body.access_token, email);
    navigate("/");
  }

  return (
    <div className={layout.authShell}>
      <form className={styles.panel} onSubmit={(e) => void onSubmit(e)} style={{ width: "min(420px, 100%)" }}>
        <h1>Log in</h1>
        <label htmlFor="login-email">Email</label>
        <input id="login-email" name="email" type="email" required data-testid="login-email" />
        <label htmlFor="login-password">Password</label>
        <input
          id="login-password"
          name="password"
          type="password"
          minLength={8}
          required
          data-testid="login-password"
        />
        {error ? <p className={styles.error}>{error}</p> : null}
        <button type="submit" data-testid="login-submit">
          Log in
        </button>
        <p className={styles.status}>
          Need an account? <Link to="/register">Register</Link>
        </p>
      </form>
    </div>
  );
}
