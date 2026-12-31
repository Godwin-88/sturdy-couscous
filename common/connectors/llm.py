"""One way to ask the AI model chosen on the Settings page.

All providers are called through the OpenAI chat format. They differ in small ways that turn a good
request into an error or an empty answer: Claude 4.7 and later and OpenAI's reasoning models refuse a
temperature, OpenAI renamed the length limit, and models that think first spend part of the limit
on it. `headroom` is that extra allowance; it is a ceiling, so unused tokens cost nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

from . import registry, store


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    url: str
    key: str
    model: str

    @property
    def headers(self) -> Dict[str, str]:
        return {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.key}"} if self.key else {})}


def build(cid: str, fields: Mapping[str, str]) -> Model:
    c = registry.BY_ID[cid]
    url = (fields.get("base_url") or str(c.llm["url"])).rstrip("/")
    return Model(cid, c.name, url, fields.get("api_key", ""), fields.get("model", ""))


def ready(cid: str) -> bool:
    return store.configured(cid) and bool(store.values(cid).get("model"))


def active() -> Optional[Model]:
    """The provider the owner chose; without a choice, the first that is set up."""
    ids = [c.id for c in registry.CONNECTORS if c.group == "ai"]
    chosen = (store.choice("ai") or {}).get("provider")
    if chosen == "none":
        return None
    order = [chosen] if chosen in ids else [*[i for i in ids if store.saved(i) is not None], "groq", "featherless", "custom_ai"]
    return next((build(i, store.values(i)) for i in order if ready(i)), None)


def request(m: Model, messages: List[dict], max_tokens: int, temperature: Optional[float] = None,
            tools: Optional[List[dict]] = None) -> Dict[str, Any]:
    q = registry.BY_ID[m.provider].llm if m.provider in registry.BY_ID else {}
    body: Dict[str, Any] = {"model": m.model, "messages": messages,
                            str(q.get("limit", "max_tokens")): max_tokens + int(q.get("headroom", 0))}
    if temperature is not None and not q.get("plain"):
        body["temperature"] = temperature
    if tools:
        body.update(tools=tools, tool_choice="auto")
    return body


def _relaxed(body: Dict[str, Any], error: str) -> Optional[Dict[str, Any]]:
    """The same request without the option the service refused, or None."""
    out = dict(body)
    if "temperature" in error and "temperature" in out:
        out.pop("temperature")
    if "max_completion_tokens" in error and "max_tokens" in out:
        out["max_completion_tokens"] = out.pop("max_tokens")
    return out if out != body else None


def _message(response) -> dict:
    response.raise_for_status()
    return response.json()["choices"][0]["message"]


def chat(m: Model, messages: List[dict], max_tokens: int = 1000, temperature: Optional[float] = None,
         tools: Optional[List[dict]] = None, timeout: float = 60.0) -> dict:
    """The assistant message."""
    import httpx

    body = request(m, messages, max_tokens, temperature, tools)
    with httpx.Client(timeout=timeout) as client:
        r = client.post(f"{m.url}/chat/completions", json=body, headers=m.headers)
        if r.status_code == 400 and (again := _relaxed(body, r.text)):
            r = client.post(f"{m.url}/chat/completions", json=again, headers=m.headers)
        return _message(r)


async def achat(m: Model, messages: List[dict], max_tokens: int = 1000, temperature: Optional[float] = None,
                timeout: float = 60.0) -> str:
    import asyncio

    return (await asyncio.to_thread(chat, m, messages, max_tokens, temperature, None, timeout)).get("content") or ""
