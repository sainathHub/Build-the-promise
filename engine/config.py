import os

PORT_BASE = int(os.environ.get("PORT_BASE", "8700"))
ENGINE_URL = os.environ.get("ENGINE_URL", f"http://127.0.0.1:{PORT_BASE}")
DEFAULT_URLS = {
    "mailbox": os.environ.get("MAILBOX_URL", f"http://127.0.0.1:{PORT_BASE + 1}"),
    "erp": os.environ.get("ERP_URL", f"http://127.0.0.1:{PORT_BASE + 2}"),
    "production": os.environ.get("PRODUCTION_URL", f"http://127.0.0.1:{PORT_BASE + 3}"),
    "customer_feed": os.environ.get("FEED_URL", f"http://127.0.0.1:{PORT_BASE + 4}"),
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
