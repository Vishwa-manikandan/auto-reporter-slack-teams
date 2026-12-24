"""Report which AI provider is actually in use.

"rules" is the built-in deterministic extractor: it reads the customer's real
messages and needs no API key. When a cloud provider is requested without a
key, reports fall back to rules, and the UI and report records say so, so rule
output is never mistaken for model output.
"""

from __future__ import annotations

from typing import Any, Dict

from app.core.config import settings

SUPPORTED_PROVIDERS = ("rules", "anthropic", "ollama", "openai")
# Older configs used "mock" for the rule extractor.
_ALIASES = {"mock": "rules"}

_DEFAULTS = {
    "openai": ("gpt-4o-mini", "https://api.openai.com/v1"),
    "anthropic": ("claude-sonnet-5-5", "https://api.anthropic.com/v1"),
    "ollama": ("llama3.2", "http://localhost:11434/v1"),
}


def provider_status() -> Dict[str, Any]:
    requested = (settings.AI_PROVIDER or "rules").strip().lower()
    requested = _ALIASES.get(requested, requested)

    if requested not in SUPPORTED_PROVIDERS:
        return {
            "provider": "rules",
            "requested_provider": requested,
            "model": None,
            "base_url": None,
            "live": False,
            "configured": False,
            "note": f"Unknown AI_PROVIDER '{requested}'. Falling back to deterministic rules.",
        }

    if requested == "rules":
        return {
            "provider": "rules",
            "requested_provider": requested,
            "model": None,
            "base_url": None,
            "live": False,
            "configured": True,
            "note": "Deterministic rule extraction. No model calls are made.",
        }

    default_model, default_url = _DEFAULTS[requested]
    model = settings.AI_MODEL or default_model
    base_url = settings.AI_API_BASE_URL or default_url

    if requested == "ollama":
        return {
            "provider": "ollama",
            "requested_provider": requested,
            "model": model,
            "base_url": base_url,
            "live": True,
            "configured": True,
            "note": f"Local Ollama at {base_url}. Reports fail if the server is not running.",
        }

    configured = bool(settings.AI_API_KEY)
    if not configured:
        return {
            "provider": "rules",
            "requested_provider": requested,
            "model": model,
            "base_url": base_url,
            "live": False,
            "configured": False,
            "note": (
                f"AI_PROVIDER={requested} but AI_API_KEY is empty. "
                "Using deterministic rules instead of calling the API."
            ),
        }

    return {
        "provider": requested,
        "requested_provider": requested,
        "model": model,
        "base_url": base_url,
        "live": True,
        "configured": True,
        "note": f"Live {requested} calls using {model}.",
    }
