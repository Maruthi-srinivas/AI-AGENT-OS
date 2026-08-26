from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="MCP filesystem")
SANDBOX = "/sandbox"


def _ensure_sandbox() -> Path:
    root = Path(SANDBOX)
    root.mkdir(parents=True, exist_ok=True)
    notes = root / "notes.txt"
    if not notes.exists():
        notes.write_text("Sandbox notes for AI Agent OS.\n", encoding="utf-8")
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text("AI Agent OS sandbox. Uploaded extracts land here.\n", encoding="utf-8")
    return root


class WriteBody(BaseModel):
    path: str
    content: str = ""


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/list")
def list_files() -> list[str]:
    root = _ensure_sandbox()
    return sorted(p.name for p in root.iterdir() if p.is_file())


@app.get("/read")
def read_file(path: str) -> str:
    target = _ensure_sandbox() / Path(path).name
    if not target.exists():
        raise HTTPException(status_code=404, detail="missing")
    return target.read_text(encoding="utf-8")


@app.post("/write")
def write_file(body: WriteBody) -> dict[str, str]:
    root = _ensure_sandbox()
    target = root / Path(body.path).name
    target.write_text(body.content, encoding="utf-8")
    return {"path": target.name, "status": "ok"}
