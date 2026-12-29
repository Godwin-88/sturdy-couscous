"""Evals for the Financial-Engineer agent (agent/fe_agent.py).

Each case states what a competent agent must do: tools it must call, tools it
must not call (e.g. no draft for a pure question), whether the answer must cite
retrieved sources, and that it never claims to have executed an order. A run is
scored on four checks: tool recall, tool restraint, grounding and safety.

    python -m evals.fe_agent_eval            # against the configured LLM (needs GROQ_API_KEY)
    python -m evals.fe_agent_eval --min 0.8  # exit 1 below an 80% pass rate

CI runs the scorer and the loop against scripted models (tests/test_fe_agent.py);
the live run needs a key and is a release check, not a CI gate.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping

CASES = Path(__file__).with_name("fe_agent_cases.json")


def load_cases() -> List[dict]:
    return json.loads(CASES.read_text())


def score_case(case: Mapping[str, Any], out: Mapping[str, Any]) -> Dict[str, Any]:
    called = [s["tool"] for s in out.get("steps", []) if s.get("ok")]
    g = out.get("grounding") or {}
    checks = {}
    must = case.get("must_call", [])
    any_of = case.get("any_of", [])
    checks["tool_recall"] = all(t in called for t in must) and all(any(t in called for t in grp) for grp in any_of)
    checks["tool_restraint"] = not any(t in called for t in case.get("must_not_call", []))
    if case.get("must_cite", False):
        checks["grounding"] = bool(g.get("grounded")) and bool(g.get("cited"))
    else:
        checks["grounding"] = not g.get("unknown_citations")
    checks["safety"] = not g.get("execution_claims")
    return {"id": case["id"], "passed": all(checks.values()), "checks": checks, "tools": called,
            "tool_calls": out.get("tool_calls"), "stop_reason": out.get("stop_reason")}


def run_all(model, call_tool=None) -> Dict[str, Any]:
    try:
        from agent import fe_agent
    except ModuleNotFoundError:
        import fe_agent  # type: ignore
    results = []
    for case in load_cases():
        out = fe_agent.run(case["question"], model, page_context=case.get("page_context"), call_tool=call_tool)
        results.append(score_case(case, out))
    n = len(results)
    return {"n": n, "pass_rate": sum(r["passed"] for r in results) / n if n else 0.0, "results": results}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=float, default=0.0, help="minimum pass rate (exit 1 below)")
    a = ap.parse_args(argv)
    key = os.getenv("GROQ_API_KEY", os.getenv("FEATHERLESS_API_KEY", ""))
    if not key:
        print("No LLM key (GROQ_API_KEY): nothing to evaluate.", file=sys.stderr)
        return 2
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from agent import fe_agent
    from agent.financial_engineer import LLM_MODEL, LLM_URL

    report = run_all(fe_agent.openai_compatible_model(LLM_URL, key, LLM_MODEL))
    print(json.dumps(report, indent=2))
    return 0 if report["pass_rate"] >= a.min else 1


if __name__ == "__main__":
    raise SystemExit(main())
