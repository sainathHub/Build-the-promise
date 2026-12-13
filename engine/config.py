import os

DEFAULT_URLS = {
    "mailbox": os.environ.get("MAILBOX_URL", "http://127.0.0.1:8701"),
    "erp": os.environ.get("ERP_URL", "http://127.0.0.1:8702"),
    "production": os.environ.get("PRODUCTION_URL", "http://127.0.0.1:8703"),
    "customer_feed": os.environ.get("FEED_URL", "http://127.0.0.1:8704"),
}
FEED_SERVICE_TOKEN = os.environ.get("FEED_SERVICE_TOKEN", "engine-service-token")
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "5"))
BACKGROUND_WORKER = os.environ.get("ENGINE_WORKER", "on") == "on"
NOTIFY_DEADLINE_MINUTES = 15
ALGORITHM_VERSION = "planner-v1"
LIKELIHOOD_VERSION = "empirical-shrunk-v1"


def llm_enabled() -> bool:
    """Read on every call so the switch can be flipped at runtime (tests, run log)."""
    return os.environ.get("LLM_ENABLED", "false").lower() in ("1", "true", "on")


LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")
