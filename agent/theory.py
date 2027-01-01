"""Finds the page of theory that answers a question (plan AIR2, AI5).

One text index in Neo4j over the names and definitions of the concepts and the principles of the plan, with English word
stems, and beside it the meaning of each text as a vector from a small model that runs here (BAAI/bge-small-en-v1.5: no key,
no question leaves the computer). The two rankings are joined by reciprocal rank (Cormack, Clarke & Buettcher 2009, k = 60).

What stays in was measured (evals/retrieval.py, `theory_measured.json`): with vectors the right page is among the first 8 far
more often than by words alone; a second model that ranks again gained less than one standard error and was left out.

A missing index is an error (`NoIndex`), never an empty answer. Until the right page is found for 80% of the test questions,
`may_cite` is False: a page may be shown, but it proves nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from common.graph import get_db
from loguru import logger

INDEX, MODEL, MODEL_DIR = "theory_text", "BAAI/bge-small-en-v1.5", os.getenv("THEORY_MODEL_DIR", "/opt/theory-model")
FIRST, NEEDED, DEPTH, K = 8, 0.80, 50, 60
MEASURED = Path(__file__).with_name("theory_measured.json")

_CREATE = """CREATE FULLTEXT INDEX theory_text IF NOT EXISTS FOR (n:Concept|Tenet|Section) ON EACH [n.name, n.definition, n.here, n.title, n.body]
             OPTIONS {indexConfig: {`fulltext.analyzer`: 'english'}}"""
_STATE = "SHOW INDEXES YIELD name, state WHERE name = $name RETURN state"
_ALL = "MATCH (n) WHERE n:Concept OR n:Tenet RETURN n"
_WORDS = "CALL db.index.fulltext.queryNodes($index, $q) YIELD node, score RETURN node, score ORDER BY score DESC LIMIT $n"
_BESIDE = """MATCH (c:Concept) WHERE c.name IN $names
             OPTIONAL MATCH (c)-[:HAS_FORMULA]->(f:Formula) OPTIONAL MATCH (c)<-[:DERIVED_FROM]-(s:Strategy)
             RETURN collect(DISTINCT f {.id, .expression}) AS formulas, collect(DISTINCT s {.name, .signal_method}) AS strategies"""
_REASON = """MATCH (g:Figure) WHERE g.term IN $terms
             OPTIONAL MATCH (g)-[:RESTS_ON]->(t:Tenet) OPTIONAL MATCH (g)-[:HAS_FORMULA]->(f:Formula)
             RETURN g.term AS term, g.first AS first, collect(DISTINCT t {.id, .definition, .here, .book, .place}) AS tenets,
                    collect(DISTINCT f {.id, .name, .expression, .rule, .engine_function, .units, .source}) AS formulas"""

STOP = frozenset("""a an the is are was were be of to in on at for from by with and or not what which who how why when where do does did can could should would may might
must i my we our you it its this that these those there than then as if so but into out up down over under only one two any all some more most less much many have has had
will shall them they he she his her their""".split())


class NoIndex(RuntimeError):
    """The text index is missing or not ready."""


def words(question: str) -> str:
    """The question without signs that the index reads as commands, and without the words that say nothing."""
    plain = re.sub(r'[+\-&|!(){}\[\]^"~*?:\\/]', " ", question).lower().replace("'s", "")
    return " ".join(w for w in plain.split() if w not in STOP and len(w) > 1)


def fused(lists: Iterable[Sequence[str]]) -> List[str]:
    """Reciprocal rank fusion: sum of 1 / (60 + place)."""
    score: Dict[str, float] = {}
    for ranked in lists:
        for i, x in enumerate(ranked):
            score[x] = score.get(x, 0.0) + 1.0 / (K + i + 1)
    return sorted(score, key=lambda x: -score[x])


def page(node: Mapping[str, Any]) -> Dict[str, Any]:
    """A node as a page: a principle has an id, a concept a name, a section of a loaded book a title."""
    get = lambda k: (node.get(k) if isinstance(node, Mapping) else getattr(node, k, None)) or None  # noqa: E731
    if get("body"):
        return {"id": f"{get('book')}, {get('chapter')}: {get('title')}", "kind": "section", "text": get("body")[:600], "here": None, "book": get("book"), "place": get("chapter")}
    tenet = get("name") is None
    return {"id": str(get("id") if tenet else get("name")), "kind": "principle" if tenet else "concept", "text": get("definition"), "here": get("here"),
            "book": get("book") or get("source") or get("source_book"), "place": get("place")}


def _props(node: Any) -> Mapping[str, Any]:
    return node if isinstance(node, Mapping) else getattr(node, "_properties", None) or {k: getattr(node, k, None) for k in ("id", "name", "definition", "here", "book", "source", "source_book", "place", "title", "body", "chapter")}


# ── the index ────────────────────────────────────────────────────────────────
def prepare() -> None:
    """Make the index if it is missing. Called when the API starts."""
    get_db(write=True).execute(_CREATE)


def problem() -> Optional[str]:
    """Why the theory cannot be searched, or None."""
    rows = list(get_db().execute_and_fetch(_STATE, {"name": INDEX}))
    if not rows:
        return "its text index is missing: restart the API, which makes it"
    return None if rows[0]["state"] == "ONLINE" else f"its text index is {str(rows[0]['state']).lower()}"


# ── meaning ──────────────────────────────────────────────────────────────────
_lock = threading.Lock()
_model: Any = None
_kept: Optional[tuple] = None          # (ids, matrix of unit vectors)


def _embedder() -> Any:
    """The model from the image, or None where it was not built in."""
    global _model
    if _model is None:
        try:
            import onnxruntime
            onnxruntime.disable_telemetry_events()
            from fastembed import TextEmbedding
            _model = TextEmbedding(MODEL, cache_dir=MODEL_DIR, local_files_only=True, threads=2)
        except Exception as exc:
            logger.warning(f"theory: search by words only, the model is not there ({type(exc).__name__})")
            _model = False
    return _model or None


def learn() -> int:
    """Vectors of all pages, from the store where the text is unchanged. Returns how many were worked out now."""
    global _kept
    import numpy as np
    from common.db import connect
    m = _embedder()
    if m is None:
        return 0
    pages = {p["id"]: p for p in (page(_props(r["n"])) for r in get_db().execute_and_fetch(_ALL))}
    text = {i: ". ".join(x for x in (i if p["kind"] == "concept" else None, p["text"], p["here"]) if x) for i, p in pages.items()}
    sha = {i: hashlib.sha256(f"{MODEL}\n{t}".encode()).hexdigest()[:24] for i, t in text.items()}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, sha, vector FROM theory_vectors")
        have = {i: v for i, s, v in cur.fetchall() if sha.get(i) == s}
    new = [i for i in text if i not in have]
    if new:
        got = dict(zip(new, m.passage_embed([text[i] for i in new])))
        have.update(got)
        from psycopg2.extras import execute_values
        with connect() as conn, conn.cursor() as cur:
            execute_values(cur, "INSERT INTO theory_vectors (id, sha, vector) VALUES %s ON CONFLICT (id) DO UPDATE SET sha = EXCLUDED.sha, vector = EXCLUDED.vector",
                           [(i, sha[i], [float(x) for x in v]) for i, v in got.items()])
    ids = sorted(text)
    x = np.array([have[i] for i in ids], dtype=np.float32)
    with _lock:
        _kept = (ids, x / np.linalg.norm(x, axis=1, keepdims=True)) if ids else None
    return len(new)


def near(question: str) -> List[str]:
    """Pages by likeness of meaning; empty when the vectors are not there (yet)."""
    import numpy as np
    with _lock:
        kept = _kept
    if kept is None or (m := _embedder()) is None:
        return []
    q = next(iter(m.query_embed([question])))
    return [kept[0][i] for i in np.argsort(-(kept[1] @ np.asarray(q, dtype=np.float32)), kind="stable")[:DEPTH]]


def start() -> None:
    """Index and vectors, in a thread of their own: the API does not wait for them."""
    def work() -> None:
        import time
        for wait in (0, 15, 60, 300):
            time.sleep(wait)
            try:
                prepare()
                n = learn()
                logger.info(f"theory: index ready, {n} texts read anew")
                return
            except Exception as exc:
                logger.warning(f"theory: not ready ({type(exc).__name__}: {str(exc)[:150]})")
    threading.Thread(target=work, name="theory", daemon=True).start()


# ── asking ───────────────────────────────────────────────────────────────────
def search(question: str, n: int = FIRST) -> Dict[str, Any]:
    """The pages that fit best. NoIndex when it cannot be searched; an empty list means that nothing fits."""
    if why := problem():
        raise NoIndex(f"the theory cannot be searched: {why}")
    db, q, pages = get_db(), words(question), {}
    by_words: List[str] = []
    for r in db.execute_and_fetch(_WORDS, {"index": INDEX, "q": q, "n": DEPTH}) if q else ():
        p = page(_props(r["node"]))
        pages[p["id"]] = p
        by_words.append(p["id"])
    by_meaning = near(question) if q else []
    order = fused([by_words, by_meaning])[:n]
    if missing := [i for i in order if i not in pages]:
        for r in db.execute_and_fetch("MATCH (n) WHERE (n:Concept AND n.name IN $ids) OR (n:Tenet AND n.id IN $ids) RETURN n", {"ids": missing}):
            p = page(_props(r["n"]))
            pages[p["id"]] = p
    return {"pages": [pages[i] for i in order if i in pages], "by": "words and meaning" if by_meaning else "words"}


def beside(names: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Formulas and strategies that hang on these concepts."""
    for r in get_db().execute_and_fetch(_BESIDE, {"names": list(names)}):
        return {"formulas": list(r["formulas"]), "strategies": list(r["strategies"])}
    return {"formulas": [], "strategies": []}


def reason(term: str) -> Dict[str, Any]:
    """The principles and formulas behind a figure of the screen; empty lists when the graph has none."""
    t = term.strip().lower()
    for r in get_db().execute_and_fetch(_REASON, {"terms": [t]}):
        first = list(r["first"] or [])
        order = sorted(r["tenets"], key=lambda x: first.index(x["id"]) if x["id"] in first else len(first))      # the most fitting first
        return {"term": t, "tenets": order, "formulas": list(r["formulas"])}
    return {"term": t, "tenets": [], "formulas": []}


def measured() -> Dict[str, Any]:
    return json.loads(MEASURED.read_text())


def may_cite() -> bool:
    return measured()["recall"] >= NEEDED


__all__ = ["NoIndex", "beside", "learn", "may_cite", "measured", "near", "page", "prepare", "problem", "reason", "search", "start"]
