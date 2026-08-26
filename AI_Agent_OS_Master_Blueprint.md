# AI Agent OS — Master Blueprint

This markdown is a short index. **Implementation order and feature split live in `VERSION_ROADMAP.md`.** The PDF is background only.

## Goal
Build a production-grade AI Agent OS with FastAPI, LangGraph, Redis, PostgreSQL, pgvector, MCP, Docker, and observability.

## Architecture
User → Frontend → FastAPI → LangGraph → Planner/Memory/RAG/Tool/Critic → Redis/Postgres/MCP/LLM

## Folder Structure
See `VERSION_ROADMAP.md` (not the PDF). Agents are LangGraph nodes in one gateway, not five HTTP services.

## Roadmap
Do **not** follow the PDF week list. Follow **versions** in `VERSION_ROADMAP.md` (v0.1 → v1.0). One version at a time.

## Cursor Rules
- One container = one runtime responsibility (gateway, worker, postgres, …).
- Everything Dockerized. No host Python/Node/DB installs.
- Write tests; run them in Compose.
- Preserve LangGraph state (Postgres checkpoints).
- Instrument with OpenTelemetry (from v0.8).
- Implement only the current version’s features.
