from __future__ import annotations

import sys
from urllib.parse import unquote, urlparse

EXAMPLE_SECRETS = {
    "JWT_SECRET": "dev-only-change-me-use-a-long-random-string",
    "POSTGRES_PASSWORD": "agent-dev-change-me",
    "MINIO_ROOT_PASSWORD": "minio-dev-change-me",
    "OPENROUTER_API_KEY": "replace-me",
    "GRAFANA_ADMIN_PASSWORD": "admin",
}


def postgres_password_from_url(url: str) -> str:
    parsed = urlparse(url.replace("postgresql+asyncpg://", "postgresql://", 1))
    return unquote(parsed.password or "")


def weak_secret_names(values: dict[str, str | None]) -> list[str]:
    weak: list[str] = []
    for key, forbidden in EXAMPLE_SECRETS.items():
        current = (values.get(key) or "").strip()
        if key == "GRAFANA_ADMIN_PASSWORD" and not current:
            weak.append(key)
            continue
        if current == forbidden:
            weak.append(key)
    return weak


def enforce_strong_secrets(
    *,
    enabled: bool,
    jwt_secret: str,
    database_url: str,
    minio_root_password: str,
    openrouter_api_key: str,
    grafana_admin_password: str,
) -> None:
    if not enabled:
        return
    weak = weak_secret_names(
        {
            "JWT_SECRET": jwt_secret,
            "POSTGRES_PASSWORD": postgres_password_from_url(database_url),
            "MINIO_ROOT_PASSWORD": minio_root_password,
            "OPENROUTER_API_KEY": openrouter_api_key,
            "GRAFANA_ADMIN_PASSWORD": grafana_admin_password,
        }
    )
    if not weak:
        return
    sys.stderr.write(
        "Refusing to start with example/default secrets: "
        + ", ".join(weak)
        + ". Set unique values in .env before using the prod overlay.\n"
    )
    raise SystemExit(1)
