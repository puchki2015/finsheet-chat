"""Optional LangSmith tracing for the existing OpenAI SDK client."""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def instrument_openai_client(client: Any, settings: Any) -> Any:
    """Wrap an OpenAI client for tracing when configured; otherwise return it unchanged."""
    if not settings.langsmith_tracing:
        return client
    if not settings.langsmith_api_key:
        logger.warning("LangSmith tracing is enabled but LANGSMITH_API_KEY is empty")
        return client

    # Pydantic reads .env into Settings without populating os.environ. LangSmith's SDK
    # reads these variables directly, so copy only the configured tracing values here.
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    has_agent_address = bool(
        settings.langsmith_agent_id and settings.langsmith_agent_environment
    )
    if has_agent_address:
        os.environ["LANGSMITH_AGENT_ID"] = settings.langsmith_agent_id
        os.environ["LANGSMITH_AGENT_ENVIRONMENT"] = settings.langsmith_agent_environment
        os.environ.pop("LANGSMITH_PROJECT", None)
    else:
        os.environ.pop("LANGSMITH_AGENT_ID", None)
        os.environ.pop("LANGSMITH_AGENT_ENVIRONMENT", None)
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project or "default"

    try:
        from langsmith.wrappers import wrap_openai

        return wrap_openai(client)
    except Exception:
        # Tracing setup must never prevent regular model calls from working.
        logger.exception("Could not initialize LangSmith tracing; continuing without tracing")
        return client
