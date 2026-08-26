from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_LATENCY = Histogram(
    "agentos_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "path", "status"],
)
RUNS = Counter("agentos_runs_total", "Agent runs by terminal status", ["status"])
TOKENS = Counter("agentos_tokens_total", "LLM tokens consumed")
TOOL_ERRORS = Counter("agentos_tool_errors_total", "MCP / tool executor errors")
REDIS_MEMORY = Counter("agentos_redis_memory_cache_total", "Long-term memory cache lookups", ["result"])
CRITIC_REVISIONS = Counter("agentos_critic_revisions_total", "Critic reject-and-retry count")


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
