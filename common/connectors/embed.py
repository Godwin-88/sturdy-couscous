"""Text to vectors, with the service set up in Settings. Books and questions must use the same one."""

from __future__ import annotations

import os
from typing import List, Optional

from loguru import logger

from . import store


def embed(texts: List[str], timeout: float = 120.0) -> Optional[List[List[float]]]:
    """One vector per text, or None when there is no service or it failed."""
    v = store.values("embeddings")
    if not v["api_key"] or not texts:
        return None
    import httpx

    batch, out = int(os.getenv("EMBEDDING_BATCH_SIZE", "16")), []
    try:
        with httpx.Client(timeout=timeout) as client:
            for i in range(0, len(texts), batch):
                r = client.post(f"{v['base_url'].rstrip('/')}/embeddings", headers={"Authorization": f"Bearer {v['api_key']}"},
                                json={"model": v["model"], "input": texts[i:i + batch]})
                r.raise_for_status()
                out += [x["embedding"][:int(v["dim"])] for x in sorted(r.json()["data"], key=lambda x: x["index"])]
        return out
    except Exception as exc:
        logger.warning(f"embedding failed ({exc}): search by words only")
        return None
