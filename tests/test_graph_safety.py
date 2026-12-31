"""Text never becomes a graph command (plan AIR3; finding AI1).

Found by test: one headline, written by the news agent, deleted every strategy in a
scratch graph. The first part is hermetic. The second needs a throwaway Neo4j
(TEST_NEO4J_PORT; user and password neo4j/testpassword) and wipes it.
"""

import ast
import os
import random
import re
import string
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

pytest.importorskip("gqlalchemy")
from common import graph  # noqa: E402

ATTACK = r"Fed holds\' WITH n MATCH (s:Strategy) DETACH DELETE s SET n.x=1, //"
SAFE_CALLS = {"label", "graph_label", "rel_type", "bounded_int"}
CYPHER = re.compile(
    r"\b(MATCH|MERGE|CREATE|UNWIND)\s*(\w+\s*=\s*)?\(|\bDETACH\s+DELETE\b|\bdb\.index\.|\bSET\s+\w+\.\w+\s*="
)


def hostile(n, seed=7):
    rng = random.Random(seed)
    bits = ["'", "\\'", "\\", '"', "`", "}", "{", ")", "//", "/*", "*/", ";", "\n", "\\u0027", "$id", "é", "\x00",
            " DETACH DELETE n ", " MATCH (s:Strategy) SET s.status='x' ", " CALL db.labels() ", " UNION "]
    return [ATTACK] + ["".join(rng.choice(bits + list(string.ascii_letters)) for _ in range(rng.randint(3, 40)))
                       for _ in range(n - 1)]


class Recorder:
    def __init__(self):
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append((query, params or {}))


def news_agent(db):
    pytest.importorskip("feedparser")
    from agent.news_agent import NewsAgent

    a = NewsAgent.__new__(NewsAgent)
    a.db = db
    return a


def article(title, i=0):
    return {"id": f"n{i}", "title": title, "tone": -0.5, "feed": title[:30], "published_at": None,
            "first_seen_at": datetime(2026, 12, 31, tzinfo=timezone.utc), "tickers": ["SPY"], "concepts": ["Inflation"]}


# ── hermetic ────────────────────────────────────────────────────────────────

def test_headlines_never_change_the_command():
    seen = set()
    for i, title in enumerate(hostile(200)):
        db = Recorder()
        assert news_agent(db)._write_to_kg([article(title, i)]) == 1
        seen.add(tuple(q for q, _ in db.calls))
        assert db.calls[0][1]["title"] == title[:200]
    assert len(seen) == 1


def _unsafe_queries(tree):
    """Queries put together from a value that did not pass one of the checking functions."""
    def text(nodes):
        return "".join(c.value for n in nodes for c in ast.walk(n)
                       if isinstance(c, ast.Constant) and isinstance(c.value, str))

    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            holes = [v.value for v in n.values if isinstance(v, ast.FormattedValue)]
            bad = [h for h in holes if not (isinstance(h, ast.Call) and getattr(h.func, "id", "") in SAFE_CALLS)]
            if bad and CYPHER.search(text(v for v in n.values if isinstance(v, ast.Constant))):
                yield n.lineno
        elif isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mod, ast.Add)):
            if any(isinstance(x, (ast.Name, ast.Attribute, ast.Call, ast.Tuple, ast.Subscript))
                   for x in (n.left, n.right)) and CYPHER.search(text([n])):
                yield n.lineno
        elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "format" and CYPHER.search(text([n.func])):
            yield n.lineno


def test_the_scanner_finds_the_old_code():
    old = "q = f\"MERGE (n:NewsEvent {{id: '{x}'}}) SET n.title = '{t}'\""
    assert list(_unsafe_queries(ast.parse(old)))
    assert list(_unsafe_queries(ast.parse("q = 'MATCH (n:%s) RETURN n' % x")))
    assert list(_unsafe_queries(ast.parse("q = 'MATCH (n) WHERE n.a = ' + x")))
    assert not list(_unsafe_queries(ast.parse("q = f'MATCH (n:{label(x)}) RETURN n'")))


def test_no_query_is_built_from_a_variable():
    bad = []
    for part in ("agent", "api", "common", "backtest", "evals", "scripts"):
        for f in (ROOT / part).rglob("*.py"):
            bad += [f"{f.relative_to(ROOT)}:{n}" for n in _unsafe_queries(ast.parse(f.read_text()))]
    assert not bad, "pass values as $parameters: " + ", ".join(bad)


@pytest.mark.parametrize("value", ["Concept) DETACH DELETE n //", "", "concept", "Concept`", None])
def test_unknown_labels_are_refused(value):
    with pytest.raises(ValueError):
        graph.label(value)
    with pytest.raises(ValueError):
        graph.rel_type(value)


@pytest.mark.parametrize("q", [
    "MATCH (n) DETACH DELETE n", "match (n) set n.x=1", "MATCH (n)\nSET\nn.x = 1", "MATCH (n) SET/**/n.x=1",
    "LOAD CSV FROM 'http://x/y' AS r RETURN r", "\\u004cOAD CSV FROM 'file:///etc/passwd' AS r RETURN r",
    "CALL apoc.load.json('http://x')", "RETURN apoc . text.join([], '')", "MATCH (n) DE/**/TACH DELETE n",
])
def test_read_guard_refuses(q):
    with pytest.raises(PermissionError):
        graph.assert_read_query(q)


def test_read_guard_permits_reading():
    graph.assert_read_query("MATCH (s:Strategy)-[:ACTIVATED_BY]->(r:Regime) RETURN s.name, count(r) AS assets LIMIT 5")


# ── against a real Neo4j ────────────────────────────────────────────────────

@pytest.fixture()
def neo(monkeypatch):
    port = os.getenv("TEST_NEO4J_PORT")
    if not port:
        if os.getenv("REQUIRE_NEO4J_TESTS") == "1":
            pytest.fail("TEST_NEO4J_PORT is required (REQUIRE_NEO4J_TESTS=1)")
        pytest.skip("TEST_NEO4J_PORT not set: Neo4j tests skipped")
    for k, v in {"NEO4J_HOST": os.getenv("TEST_NEO4J_HOST", "localhost"), "NEO4J_PORT": port, "NEO4J_USER": "neo4j",
                 "NEO4J_PASSWORD": "testpassword", "MEMGRAPH_ONLY": ""}.items():
        monkeypatch.setenv(k, v)
    db = graph.get_db(write=True)
    db.execute("MATCH (n) DETACH DELETE n")
    db.execute("UNWIND range(1, 5) AS i CREATE (:Strategy {name: 's' + i, status: 'active'})")
    db.execute("CREATE (:Ticker {symbol: 'SPY'}), (:Concept {name: 'Inflation'})")
    return db


def _count(db, kind):
    return list(db.execute_and_fetch("MATCH (n) WHERE $k IN labels(n) RETURN count(n) AS c", {"k": kind}))[0]["c"]


def test_the_headline_that_deleted_the_graph_is_only_text(neo):
    titles = hostile(200)
    n = news_agent(neo)._write_to_kg([article(t, i) for i, t in enumerate(titles)])
    assert n == 200
    assert _count(neo, "Strategy") == 5
    assert list(neo.execute_and_fetch("MATCH (n) RETURN count(n) AS c"))[0]["c"] == 207
    rows = {r["id"]: r["t"] for r in neo.execute_and_fetch("MATCH (n:NewsEvent) RETURN n.id AS id, n.title AS t")}
    assert all(rows[f"n{i}"] == t[:200] for i, t in enumerate(titles))
    assert [r["s"] for r in neo.execute_and_fetch("MATCH (s:Strategy) RETURN DISTINCT s.status AS s")] == ["active"]


@pytest.mark.parametrize("q", ["MATCH (s:Strategy) DETACH DELETE s", "MATCH (s:Strategy) SET s.status = 'x'",
                               "CREATE (:Strategy {name: 'evil'})", "MATCH (s) WITH s \\u0044ELETE s"])
def test_the_database_refuses_writes_on_the_default_connection(neo, q):
    db = graph.get_db()
    for run in (db.execute, lambda x: list(db.execute_and_fetch(x))):
        with pytest.raises(Exception, match="(?i)access mode|read access"):
            run(q)
    assert _count(neo, "Strategy") == 5
    assert _count(db, "Strategy") == 5  # reading works
