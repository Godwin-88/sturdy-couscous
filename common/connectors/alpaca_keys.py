"""Keeps an Alpaca client on the keys saved in Settings, without a restart."""

from __future__ import annotations

from . import store


def refresh(obj, *cached: str) -> None:
    """Give `obj` the current keys if they changed since last time, and drop its cached clients.
    Keys set by hand on the object (tests) stay until the configured ones change."""
    v = store.values("alpaca")
    now = (v["key_id"], v["secret_key"], v["base_url"])
    if getattr(obj, "_keys", None) == now:
        return
    obj._keys = now
    obj.key_id, obj.secret_key = now[0], now[1]
    if hasattr(obj, "base_url"):
        obj.base_url = now[2]
        obj.paper = now[2].startswith("https://paper-api")
    for name in cached:
        setattr(obj, name, None)
    if hasattr(obj, "_cache"):
        obj._cache = {}


# Seconds to reach Alpaca, and to wait for its answer.
LIMITS = (5.0, 25.0)


def bounded(client):
    """The same client with a time limit on every request. The library sets none, so a connection that is dropped
    without a word would stop the agent for good. An order that runs into the limit is `unknown`, not refused."""
    session = client._session
    send = session.request

    def request(method, url, **opts):
        opts.setdefault("timeout", LIMITS)
        return send(method, url, **opts)
    session.request = request
    return client
