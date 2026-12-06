"""
LLM router: tries free AI services in order and falls back automatically.

    Gemini (Google)  ->  Groq  ->  OpenRouter (free models)

All three speak the same "OpenAI-compatible" chat format, so one small client
works for all of them. Only the address, key and model names differ.

What happens when a service fails:
  - 429 "too many requests": that service rests for a while (it told us how
    long, or 60 s), and we move on to the next one.
  - Model not found (400/404): that model is skipped for an hour (Google
    retires models from time to time), and we try the next model.
  - Wrong key (401/403): the service is switched off until the next restart.
  - Timeout / server error: short rest (30 s), move on.
If every service is resting, we raise AllProvidersBusy and the chat shows
"Guruji abhi dhyaan mein hain..." and keeps the message to answer later.

Paid mode (Stage 7): when LLM_PAID_MODE=true, paying members' messages go
ONLY to the paid API (never to free tiers that may train on data).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import httpx

from app.config import Settings, get_settings

log = logging.getLogger("guruji.llm")


class AllProvidersBusy(Exception):
    """Every configured AI service is unavailable right now."""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    models: list[str]
    extra_headers: dict[str, str] = field(default_factory=dict)
    extra_body: dict = field(default_factory=dict)
    # runtime state
    resting_until: float = 0.0
    disabled: bool = False
    last_error: str = ""
    model_resting_until: dict[str, float] = field(default_factory=dict)
    basic_only_models: set[str] = field(default_factory=set)  # models that reject our optional settings

    def available(self, now: float) -> bool:
        return not self.disabled and now >= self.resting_until


def _split(models: str) -> list[str]:
    return [m.strip() for m in models.split(",") if m.strip()]


def build_free_providers(s: Settings) -> list[Provider]:
    providers = []
    if s.gemini_api_key:
        providers.append(Provider(
            "gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
            s.gemini_api_key.get_secret_value(), _split(s.gemini_models),
            # Fastest thinking level, set the way Google's docs describe for its
            # OpenAI-compatible endpoint. Models that reject it are retried without.
            extra_body={"extra_body": {"google": {"thinking_config": {"thinking_level": "minimal"}}}},
        ))
    if s.groq_api_key:
        providers.append(Provider(
            "groq", "https://api.groq.com/openai/v1",
            s.groq_api_key.get_secret_value(), _split(s.groq_models),
        ))
    if s.openrouter_api_key:
        providers.append(Provider(
            "openrouter", "https://openrouter.ai/api/v1",
            s.openrouter_api_key.get_secret_value(), _split(s.openrouter_models),
            extra_headers={"X-Title": "AI Guruji"},
        ))
    return providers


def build_paid_providers(s: Settings) -> list[Provider]:
    if not s.paid_llm_api_key:
        return []
    return [Provider("paid", s.paid_llm_base_url.rstrip("/"),
                     s.paid_llm_api_key.get_secret_value(), [s.paid_llm_model])]


class LLMRouter:
    def __init__(self, free: list[Provider], paid: list[Provider] | None = None,
                 paid_mode: bool = False, timeout: float = 20.0,
                 client: httpx.Client | None = None):
        self.free = free
        self.paid = paid or []
        self.paid_mode = paid_mode
        self.client = client or httpx.Client(timeout=timeout)

    @classmethod
    def from_settings(cls, s: Settings | None = None) -> "LLMRouter":
        s = s or get_settings()
        return cls(build_free_providers(s), build_paid_providers(s),
                   paid_mode=s.llm_paid_mode, timeout=s.llm_timeout_seconds)

    def providers_for(self, paid_member: bool) -> list[Provider]:
        if self.paid_mode and paid_member:
            return self.paid  # privacy: paid members never fall back to free tiers
        return self.free

    def status(self) -> list[dict]:
        now = time.monotonic()
        return [{"name": p.name, "disabled": p.disabled,
                 "resting_seconds": max(0, round(p.resting_until - now)),
                 "last_error": p.last_error}
                for p in self.free + self.paid]

    def explain_busy(self, paid_member: bool = False) -> str:
        """One line for the owner: why no AI answered."""
        providers = self.providers_for(paid_member)
        if not providers:
            return "No AI key found. Add GEMINI_API_KEY in Render → Environment."
        return " | ".join(f"{p.name}: {p.last_error or 'resting'}" for p in providers)

    # ------------------------------------------------------------------ core
    def chat(self, messages: list[dict], *, paid_member: bool = False,
             max_tokens: int = 350, temperature: float = 0.7, json_mode: bool = False) -> LLMResult:
        providers = self.providers_for(paid_member)
        if not providers:
            raise AllProvidersBusy("No AI service is configured (add an API key in Render).")

        for provider in providers:
            now = time.monotonic()
            if not provider.available(now):
                continue
            for model in provider.models:
                if provider.model_resting_until.get(model, 0) > now:
                    continue
                result = self._try(provider, model, messages, max_tokens, temperature, json_mode)
                if result is not None:
                    return result
                if not provider.available(time.monotonic()):
                    break  # whole provider is resting now; go to the next one
        raise AllProvidersBusy("All AI services are busy or unavailable.")

    def _try(self, p: Provider, model: str, messages: list[dict],
             max_tokens: int, temperature: float, json_mode: bool = False) -> LLMResult | None:
        basic = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        body = dict(basic) if model in p.basic_only_models else {**basic, **p.extra_body}
        if json_mode and model not in p.basic_only_models:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {p.api_key}", **p.extra_headers}
        started = time.monotonic()
        try:
            r = self.client.post(f"{p.base_url}/chat/completions", json=body, headers=headers)
            if (r.status_code == 400 and body != basic and not _location_blocked(r)
                    and any(w in r.text.lower() for w in ("reasoning", "thinking", "extra_body", "response_format",
                                                          "json", "unknown", "unsupported", "invalid"))):
                # Some models don't accept our optional settings: retry with the basics only,
                # and remember that, so later messages don't waste a request.
                r = self.client.post(f"{p.base_url}/chat/completions", json=basic, headers=headers)
                if r.status_code == 200:
                    p.basic_only_models.add(model)
        except httpx.TimeoutException:
            log.warning("%s/%s timed out", p.name, model)
            p.last_error = f"{model}: timed out"
            p.resting_until = time.monotonic() + 30
            return None
        except httpx.HTTPError as exc:
            log.warning("%s/%s network error: %s", p.name, model, exc)
            p.last_error = f"{model}: network error"
            p.resting_until = time.monotonic() + 30
            return None

        if r.status_code == 200:
            try:
                data = r.json()
                text = (data["choices"][0]["message"]["content"] or "").strip()
            except (ValueError, KeyError, IndexError, TypeError):
                log.warning("%s/%s returned an unexpected body", p.name, model)
                p.last_error = f"{model}: unexpected reply format"
                return None
            if not text:
                log.warning("%s/%s returned an empty reply", p.name, model)
                p.last_error = f"{model}: empty reply"
                return None
            usage = data.get("usage") or {}
            p.last_error = ""
            return LLMResult(text, p.name, model,
                             usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                             round(time.monotonic() - started, 2))

        if r.status_code == 429:
            wait = _retry_after(r) or 60
            log.warning("%s rate-limited; resting %ss", p.name, wait)
            p.resting_until = time.monotonic() + wait
            p.last_error = f"{model}: too many requests (free limit), resting {int(wait)}s"
        elif r.status_code in (401, 403):
            log.error("%s rejected the API key (HTTP %s) — check it in Render", p.name, r.status_code)
            p.disabled = True
            p.last_error = f"key rejected (HTTP {r.status_code}) — check the key in Render"
        elif _location_blocked(r):
            # Google refuses requests from some server regions (e.g. Render Singapore).
            log.error("%s refuses this server's location — switching it off", p.name)
            p.disabled = True
            p.last_error = ("server location blocked by Google (Render region). "
                            "Add GROQ_API_KEY, or move the Render service to Oregon")
        elif r.status_code in (400, 404):
            log.warning("%s model %s unavailable (HTTP %s): %s", p.name, model, r.status_code, r.text[:200])
            p.model_resting_until[model] = time.monotonic() + 3600
            p.last_error = f"{model}: not available (HTTP {r.status_code}) {_short(r.text)}"
        else:
            log.warning("%s/%s HTTP %s", p.name, model, r.status_code)
            p.resting_until = time.monotonic() + 30
            p.last_error = f"{model}: server error HTTP {r.status_code}"
        return None


def _location_blocked(r: httpx.Response) -> bool:
    return r.status_code in (400, 403, 412) and "location is not supported" in r.text.lower()


def _short(text: str) -> str:
    return " ".join(text.split())[:160]


def _retry_after(r: httpx.Response) -> float | None:
    value = r.headers.get("retry-after")
    try:
        return min(float(value), 600) if value else None
    except ValueError:
        return None
