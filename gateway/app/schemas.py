from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    tenant_name: str | None = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=16)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"


class MeResponse(BaseModel):
    id: str
    email: str
    tenant_id: str
    tenant_name: str


class ChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    run_id: str
    conversation_id: str


class RunResponse(BaseModel):
    id: str
    status: str
    conversation_id: str | None
    input: str | None
    error: str | None
    created_at: str | None = None


class RunListResponse(BaseModel):
    items: list[RunResponse]
    next_cursor: str | None = None


class MemoryItem(BaseModel):
    id: str
    kind: str
    content: str


class DocumentItem(BaseModel):
    id: str
    filename: str
    status: str
    error: str | None = None


class ApprovalRequest(BaseModel):
    approve: bool


class ToolsUpdate(BaseModel):
    tools: list[str]


class AgentConfigUpdate(BaseModel):
    nodes: dict[str, bool] | None = None
    tools: list[str] | None = None
    limits: dict | None = None
