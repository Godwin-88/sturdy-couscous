"""Import GraphAlpha's agent modules both as `agent.<name>` (API) and `<name>` (agent container)."""

from __future__ import annotations

import importlib


def agent_module(name: str):
    try:
        return importlib.import_module(f"agent.{name}")
    except ModuleNotFoundError as exc:
        if exc.name not in ("agent", f"agent.{name}"):
            raise
        return importlib.import_module(name)
