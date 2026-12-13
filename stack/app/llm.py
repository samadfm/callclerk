"""Free-tier text LLM chain for post-call work (summary, pitch, lessons).

TEXT_LLM_CHAIN="groq:openai/gpt-oss-120b,nvidia:<model>,gemini:gemini-flash-latest"
Each provider is OpenAI-compatible; the first one that answers wins. Providers without a key are skipped.
"""
import json
import logging
import re

import httpx

import settings

log = logging.getLogger("llm")

PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GOOGLE_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}
DEFAULT_CHAIN = "gemini:gemini-flash-latest"


def chain() -> list[tuple[str, str, str]]:
    out = []
    for item in (settings.get("TEXT_LLM_CHAIN") or DEFAULT_CHAIN).split(","):
        name, _, model = item.strip().partition(":")
        if name in PROVIDERS and model:
            base, key_env = PROVIDERS[name]
            key = settings.get(key_env)
            if key:
                out.append((base, key, model))
    return out


async def complete(system: str, user: str, json_mode: bool = False, timeout: float = 20) -> str:
    errors = []
    async with httpx.AsyncClient(timeout=timeout) as c:
        for base, key, model in chain():
            body = {"model": model, "temperature": 0.2,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            try:
                r = await c.post(f"{base}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"] or ""
            except Exception as e:  # try the next provider
                errors.append(f"{model}: {type(e).__name__} {str(e)[:120]}")
    raise RuntimeError("all text LLMs failed: " + " | ".join(errors) if errors else "no text LLM configured")


async def complete_json(system: str, user: str) -> dict:
    raw = await complete(system, user, json_mode=True)
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)
