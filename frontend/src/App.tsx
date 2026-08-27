import { type ReactNode, useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, AuthError, refreshAccess } from "./api/client";
import { clearSession, getAccessToken, isSignedIn, setSession } from "./auth/session";
import { Layout } from "./components/Layout";
import { AgentsPage } from "./pages/Agents";
import { ChatPage } from "./pages/Chat";
import { DocumentsPage } from "./pages/Documents";
import { LoginPage } from "./pages/Login";
import { MemoryPage } from "./pages/Memory";
import { RegisterPage } from "./pages/Register";
import { RunsPage } from "./pages/Runs";

function Guard({ children }: { children: ReactNode }) {
  if (!isSignedIn()) return <Navigate to="/login" replace />;
  return <Layout>{children}</Layout>;
}

export function App() {
  const [ready, setReady] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    void (async () => {
      if (!isSignedIn()) {
        const ok = await refreshAccess();
        if (ok) {
          const me = await api("/me");
          if (me.ok) {
            const body = (await me.json()) as { email?: string };
            setSession(getAccessToken() || "", body.email);
          }
        }
      }
      setReady(true);
    })();
  }, []);

  useEffect(() => {
    const onError = (event: PromiseRejectionEvent) => {
      if (event.reason instanceof AuthError) {
        clearSession();
        navigate("/login");
      }
    };
    window.addEventListener("unhandledrejection", onError);
    return () => window.removeEventListener("unhandledrejection", onError);
  }, [navigate]);

  if (!ready) return <p style={{ padding: 24, color: "#9aa3b2" }}>Loading…</p>;

  const publicPath = location.pathname === "/login" || location.pathname === "/register";
  if (isSignedIn() && publicPath) return <Navigate to="/" replace />;

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route
        path="/"
        element={
          <Guard>
            <ChatPage />
          </Guard>
        }
      />
      <Route
        path="/agents"
        element={
          <Guard>
            <AgentsPage />
          </Guard>
        }
      />
      <Route
        path="/documents"
        element={
          <Guard>
            <DocumentsPage />
          </Guard>
        }
      />
      <Route
        path="/memory"
        element={
          <Guard>
            <MemoryPage />
          </Guard>
        }
      />
      <Route
        path="/runs"
        element={
          <Guard>
            <RunsPage />
          </Guard>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
