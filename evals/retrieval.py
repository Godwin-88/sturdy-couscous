"""Does the theory search find the right page? (plan AIR2, T168: score retrieval by itself, against known answers)

    python -m evals.retrieval            # the live graph: recall, precision, reciprocal rank, average precision
    python -m evals.retrieval --keep     # and write agent/theory_measured.json, which decides whether the chat may cite

Questions: the quiz of the graph, each linked to the concept that it tests, and 60 written in plain words from the
principles of the plan (retrieval_cases.json) before the search was built."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

CASES = Path(__file__).with_name("retrieval_cases.json")
_QUIZ = "MATCH (q:QuizQuestion)-[:TESTS]->(c:Concept) RETURN q.question AS question, collect(c.name) AS right ORDER BY question"


def measure(search: Callable[[str], Sequence[str]], cases: Sequence[Tuple[str, Sequence[str]]], first: int = 8) -> Dict[str, Any]:
    """Among the first 8 (Manning, Raghavan & Schütze, ch. 8). recall: share of questions with a right page; its error is that of
    a share; precision: right ones of 8; mrr: 1 / place of the first right one; map: mean of the precision at each right one."""
    recall = precision = mrr = ap = 0.0
    lost: List[str] = []
    for question, right in cases:
        hits = [x in right for x in list(search(question))[:first]]
        at = [i for i, h in enumerate(hits) if h]
        recall += bool(at)
        precision += sum(hits) / first
        mrr += 1 / (at[0] + 1) if at else 0.0
        ap += sum((k + 1) / (i + 1) for k, i in enumerate(at)) / min(len(right), first)
        if not at:
            lost.append(question)
    n = len(cases)
    r = recall / n
    return {"questions": n, "recall": r, "error": math.sqrt(r * (1 - r) / n), "precision": precision / n, "mrr": mrr / n, "map": ap / n, "lost": lost}


def cases() -> Dict[str, List[Tuple[str, List[str]]]]:
    from common.graph import get_db
    return {"quiz": [(r["question"], list(r["right"])) for r in get_db().execute_and_fetch(_QUIZ)],
            "principles": [(q, right) for q, right in json.loads(CASES.read_text())]}


def main() -> int:
    from common import clock
    try:
        from agent import theory
    except ModuleNotFoundError as e:
        if e.name != "agent":
            raise
        import theory
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--keep", action="store_true")
    keep = a.parse_args().keep
    theory.prepare()
    theory.learn()
    sets, by = cases(), theory.search("volatility")["by"]
    ask = lambda q: [p["id"] for p in theory.search(q)["pages"]]  # noqa: E731
    got = {k: measure(ask, v) for k, v in sets.items()}
    whole = measure(ask, [c for v in sets.values() for c in v])
    for k, m in {**got, "all": whole}.items():
        print(f"{k:11s} {m['questions']:3d} questions  recall {m['recall']:.0%} ± {m['error']:.0%}  precision {m['precision']:.2f}  reciprocal rank {m['mrr']:.2f}  average precision {m['map']:.2f}")
    print(f"searched by {by}; {theory.NEEDED:.0%} are needed before the chat may cite theory")
    if keep:
        short = lambda m: {k: round(v, 4) if isinstance(v, float) else v for k, v in m.items() if k != "lost"}  # noqa: E731
        theory.MEASURED.write_text(json.dumps({"at": clock.utc().date().isoformat(), "by": by, **short(whole), "sets": {k: short(m) for k, m in got.items()}}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
