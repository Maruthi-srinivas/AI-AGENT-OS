from app.core.checkpointer import close_checkpointer
from app.core.queue import redis_settings
from app.core.telemetry import setup_tracer
from app.workers.jobs import ingest_document, resume_agent_job, run_agent_job


async def startup(ctx: dict) -> None:
    setup_tracer("worker")
    ctx["started"] = True


async def shutdown(ctx: dict) -> None:
    await close_checkpointer()


class WorkerSettings:
    functions = [run_agent_job, resume_agent_job, ingest_document]
    redis_settings = redis_settings()
    on_startup = startup
    on_shutdown = shutdown
    job_timeout = 180
    max_tries = 3
    retry_jobs = True
