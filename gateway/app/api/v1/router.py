from fastapi import APIRouter, Depends

from app.api.v1 import agent, auth, chat, documents, memory, runs, tools
from app.schemas import ChatResponse, DocumentItem, MeResponse, MemoryItem, RunListResponse, RunResponse, TokenResponse

router = APIRouter()

router.add_api_route(
    "/auth/register",
    auth.register,
    methods=["POST"],
    response_model=TokenResponse,
    dependencies=[Depends(auth.rate_limit_auth)],
)
router.add_api_route(
    "/auth/login",
    auth.login,
    methods=["POST"],
    response_model=TokenResponse,
    dependencies=[Depends(auth.rate_limit_auth)],
)
router.add_api_route(
    "/auth/refresh",
    auth.refresh,
    methods=["POST"],
    response_model=TokenResponse,
    dependencies=[Depends(auth.rate_limit_auth)],
)
router.add_api_route("/auth/logout", auth.logout, methods=["POST"])
router.add_api_route("/me", auth.me, methods=["GET"], response_model=MeResponse)
router.add_api_route("/chat", chat.chat, methods=["POST"], response_model=ChatResponse)
router.add_api_route("/runs", runs.list_runs, methods=["GET"], response_model=RunListResponse)
router.add_api_route("/runs/{run_id}", runs.get_run, methods=["GET"], response_model=RunResponse)
router.add_api_route("/runs/{run_id}/events", runs.run_events, methods=["GET"])
router.add_api_route("/runs/{run_id}/approvals", tools.approve_run, methods=["POST"])
router.add_api_route("/memory", memory.get_memory, methods=["GET"], response_model=list[MemoryItem])
router.add_api_route("/documents/upload", documents.upload_document, methods=["POST"], response_model=DocumentItem)
router.add_api_route("/documents", documents.list_documents, methods=["GET"], response_model=list[DocumentItem])
router.add_api_route("/tools", tools.list_tools, methods=["GET"])
router.add_api_route("/tools", tools.update_tools, methods=["PUT"])
router.add_api_route("/agent", agent.get_agent, methods=["GET"])
router.add_api_route("/agent", agent.update_agent, methods=["PUT"])
