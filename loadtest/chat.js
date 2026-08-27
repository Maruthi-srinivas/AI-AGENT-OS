import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 5,
  duration: "30s",
};

const BASE = __ENV.BASE_URL || "http://caddy:8080";

let token;

export default function () {
  const health = http.get(`${BASE}/health`);
  check(health, { "health 200": (r) => r.status === 200 });

  if (!token) {
    const email = `k6-${__VU}-${Date.now()}@example.com`;
    const register = http.post(
      `${BASE}/api/v1/auth/register`,
      JSON.stringify({ email, password: "correct-horse", tenant_name: "Load" }),
      { headers: { "Content-Type": "application/json" } },
    );
    check(register, { "register 200": (r) => r.status === 200 });
    token = register.json("access_token");
  }

  const chat = http.post(
    `${BASE}/api/v1/chat`,
    JSON.stringify({ content: "Hello there" }),
    {
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
    },
  );
  check(chat, { "chat 200": (r) => r.status === 200 });
  sleep(1);
}
