import json
import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from app.core.config import settings


class AIProviderError(Exception):
    pass


class AIProvider(ABC):
    @abstractmethod
    async def generate(self, messages: List[Dict[str, Any]], prompt: str, **kwargs) -> str:
        pass


class OpenAIProvider(AIProvider):
    def __init__(self):
        self.api_key = getattr(settings, "AI_API_KEY", None) or os.getenv("AI_API_KEY")
        self.model = getattr(settings, "AI_MODEL", None) or os.getenv("AI_MODEL", "gpt-4o-mini")
        self.base_url = getattr(settings, "AI_API_BASE_URL", None) or os.getenv("AI_API_BASE_URL", "https://api.openai.com/v1")
        self.timeout = int(getattr(settings, "AI_REQUEST_TIMEOUT", None) or os.getenv("AI_REQUEST_TIMEOUT", "60"))

    async def generate(self, messages: List[Dict[str, Any]], prompt: str, **kwargs) -> str:
        if not self.api_key:
            raise AIProviderError("AI_API_KEY not configured")
        try:
            import httpx

            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": prompt}] + [{"role": "user", "content": json.dumps(messages[-100:])}],
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise AIProviderError(f"AI API error {resp.status_code}")
                data = resp.json()
                return data["choices"][0]["message"]["content"]
        except AIProviderError:
            raise
        except Exception as e:
            raise AIProviderError(str(e))


class AnthropicProvider(AIProvider):
    def __init__(self):
        self.api_key = getattr(settings, "AI_API_KEY", None) or os.getenv("AI_API_KEY")
        self.model = getattr(settings, "AI_MODEL", None) or os.getenv("AI_MODEL", "claude-sonnet-5-5")
        self.base_url = getattr(settings, "AI_API_BASE_URL", None) or os.getenv("AI_API_BASE_URL", "https://api.anthropic.com/v1")
        self.timeout = int(getattr(settings, "AI_REQUEST_TIMEOUT", None) or os.getenv("AI_REQUEST_TIMEOUT", "60"))

    async def generate(self, messages: List[Dict[str, Any]], prompt: str, **kwargs) -> str:
        if not self.api_key:
            raise AIProviderError("AI_API_KEY not configured")
        try:
            import httpx

            headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
            payload = {
                "model": self.model,
                "max_tokens": 2048,
                "system": prompt,
                "messages": [{"role": "user", "content": json.dumps(messages[-100:])}],
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/messages", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise AIProviderError(f"AI API error {resp.status_code}")
                data = resp.json()
                return data["content"][0]["text"]
        except AIProviderError:
            raise
        except Exception as e:
            raise AIProviderError(str(e))


class OllamaProvider(AIProvider):
    def __init__(self):
        self.model = getattr(settings, "AI_MODEL", None) or os.getenv("AI_MODEL", "llama3.2")
        self.base_url = getattr(settings, "AI_API_BASE_URL", None) or os.getenv("AI_API_BASE_URL", "http://localhost:11434/v1")
        self.timeout = int(getattr(settings, "AI_REQUEST_TIMEOUT", None) or os.getenv("AI_REQUEST_TIMEOUT", "120"))

    async def generate(self, messages: List[Dict[str, Any]], prompt: str, **kwargs) -> str:
        try:
            import httpx

            headers = {"Content-Type": "application/json"}
            payload = {
                "model": self.model,
                "messages": [{"role": "system", "content": prompt}] + [{"role": "user", "content": json.dumps(messages[-100:])}],
                "temperature": 0.1,
                "format": "json",
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise AIProviderError(f"AI API error {resp.status_code}")
                data = resp.json()
                return data["choices"][0]["message"]["content"]
        except AIProviderError:
            raise
        except Exception as e:
            raise AIProviderError(str(e))


class AIProviderFactory:
    """Builds the configured model provider.

    There is no stub provider: when no model is configured, callers use the
    deterministic rule extractor instead (see app.services.ai_status).
    """

    _PROVIDERS = {"anthropic": "AnthropicProvider", "ollama": "OllamaProvider", "openai": "OpenAIProvider"}

    @staticmethod
    def create(provider: Optional[str] = None) -> AIProvider:
        name = (provider or getattr(settings, "AI_PROVIDER", None) or "").strip().lower()
        cls_name = AIProviderFactory._PROVIDERS.get(name)
        if cls_name is None:
            raise AIProviderError(f"No model provider configured (AI_PROVIDER={name or 'unset'})")
        return globals()[cls_name]()
