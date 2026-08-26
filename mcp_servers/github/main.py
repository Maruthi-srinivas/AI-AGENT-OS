import os

import httpx
from fastapi import FastAPI, HTTPException

app = FastAPI(title="MCP github")
TOKEN = os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN", "")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/file")
async def get_file(path: str = "README.md", owner: str = "", repo: str = "") -> str:
    if not TOKEN or TOKEN.lower() in {"", "replace-me"}:
        raise HTTPException(status_code=503, detail="GITHUB_PERSONAL_ACCESS_TOKEN missing")
    default = os.environ.get("GITHUB_DEFAULT_REPO", "")
    if (not owner or not repo) and "/" in default:
        owner, repo = default.split("/", 1)
    if not owner or not repo:
        raise HTTPException(status_code=400, detail="owner/repo required")
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        res = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Accept": "application/vnd.github.raw",
                "User-Agent": "ai-agent-os",
            },
        )
    if res.status_code >= 400:
        raise HTTPException(status_code=res.status_code, detail=res.text[:500])
    return res.text
