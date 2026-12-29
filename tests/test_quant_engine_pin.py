"""The Rust engine is pinned to one commit everywhere it is built."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _refs():
    ci = re.search(r"QUANT_ENGINE_REF:\s*([0-9a-f]{40})", (ROOT / ".github/workflows/ci.yml").read_text())
    out = {"ci": ci and ci.group(1)}
    for f in ("api/Dockerfile", "agent/Dockerfile"):
        m = re.search(r"ARG QUANT_ENGINE_REF=([0-9a-f]{40})", (ROOT / f).read_text())
        out[f] = m and m.group(1)
    return out


def test_engine_ref_is_a_full_sha_and_identical_everywhere():
    refs = _refs()
    assert all(refs.values()), refs
    assert len(set(refs.values())) == 1, refs
