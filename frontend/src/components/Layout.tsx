import { type ReactNode } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { clearSession, getEmail } from "../auth/session";
import styles from "../styles/layout.module.css";
import page from "../styles/pages.module.css";

export function Layout({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  async function logout() {
    await api("/auth/logout", { method: "POST", retry: false }).catch(() => undefined);
    clearSession();
    navigate("/login");
  }
  return (
    <div className={styles.shell}>
      <nav className={styles.nav}>
        <div className={styles.brand}>AI Agent OS</div>
        <NavLink to="/" className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`} end>
          Chat
        </NavLink>
        <NavLink to="/agents" className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}>
          Agents
        </NavLink>
        <NavLink to="/documents" className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}>
          Documents
        </NavLink>
        <NavLink to="/memory" className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}>
          Memory
        </NavLink>
        <NavLink to="/runs" className={({ isActive }) => `${styles.link} ${isActive ? styles.active : ""}`}>
          Runs
        </NavLink>
      </nav>
      <div className={styles.main}>
        <div className={styles.top}>
          <span className={styles.who}>{getEmail() || "Signed in"}</span>
          <button className={page.secondary} type="button" onClick={() => void logout()}>
            Log out
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
