"""Knowledge-graph access (GQLAlchemy on Neo4j Community): the only connection factory.

Two rules keep text from ever becoming a command (plan AIR3):

1. Values travel as parameters (`$name`), never inside the query text. Where Cypher
   cannot take a parameter (labels, relation types, path lengths), the value goes
   through `label()`, `rel_type()` or `bounded_int()`, which accept only known names
   or whole numbers in a range. `tests/test_graph_safety.py` fails the build when a
   query is assembled any other way.
2. `get_db()` is read-only: Neo4j itself refuses a write in a READ session, whatever
   the query says. The few writers ask for `get_db(write=True)`. Neo4j Community has
   no roles (every login is an administrator), so this is the strongest limit the
   database can enforce for us.

Env vars (Neo4j-first; legacy MEMGRAPH_* names honoured as fallback so old
.env files don't break; MEMGRAPH_ONLY=1 forces the legacy Memgraph driver):
  NEO4J_HOST       default "neo4j"
  NEO4J_PORT       default "7687"
  NEO4J_USER       default "neo4j"
  NEO4J_PASSWORD   default "graphalpha"   (matches docker-compose default)
  NEO4J_ENCRYPTED  default "false"        (set "true" for neo4j+s:// / AuraDB)
"""
from __future__ import annotations

import os
import re

from gqlalchemy import Memgraph, Neo4j
from gqlalchemy.connection import Neo4jConnection, _convert_neo4j_value

# Everything the graph files and the agents create. A new type is added here first.
LABELS = frozenset("""
AMMPool Asset Attestation Book Borrower Capability Category Collateral Concept CreditDecision
CreditExecution Domain EarningsEvent Epic EventContract EventWindow Evidence Exposure Feature Figure Formula GraphFiles
LendingPool Liability MacroEvent MarketCategory MarketRegime NewsEntity NewsEvent OracleFeed Override
Parameter PerpetualMarket Position QuizQuestion Regime RiskModel RiskObservation Section Signal Strategy
SubDomain Tenet Ticker Transaction VaultStrategy Wallet
""".split())
REL_TYPES = frozenset("""
ACTIVATED_BY ACTIVATES ACTIVATES_IN AFFECTS AUTHENTICATED_BY BASED_ON BELONGS_TO BELONGS_TO_SECTOR
CONTRADICTED_BY CORRELATED_WITH COVERS DERIVED_FROM EVALUATED_BY EXECUTED_AS FITTED_TO GENERALIZES_TO
GOVERNED_BY HAS_CHAPTER HAS_COLLATERAL HAS_DECISION HAS_EVIDENCE HAS_EXPOSURE HAS_FEATURE HAS_FORMULA
HAS_LIABILITY HAS_OVERRIDE HAS_SIGNAL HAS_TRANSACTION HAS_WALLET HEDGES HELD_AT HOLDS INVESTS_IN MENTIONS
MONITORS MOTIVATES OCCURS_IN OWNS PARENT_OF PREREQ_OF PRICED_BY PROVIDES_LIQUIDITY_TO REFERENCES RELATED_TO RESTS_ON
REPLICATES_WITH REPRESENTED_BY RESOLVED_BY RESOLVES SENTIMENT_ON SUPPORTED_BY TARGETS TESTS TRAINED_BY
TRANSMITS_TO USES_PARAM VERIFIED_BY
""".split())


def label(name: str) -> str:
    """A node label that may stand in query text; anything unknown is an error."""
    if name not in LABELS:
        raise ValueError(f"unknown graph label {str(name)[:40]!r}")
    return name


def rel_type(name: str) -> str:
    """A relation type that may stand in query text; anything unknown is an error."""
    if name not in REL_TYPES:
        raise ValueError(f"unknown graph relation {str(name)[:40]!r}")
    return name


def bounded_int(value, lo: int, hi: int) -> int:
    """A whole number for the places where Cypher takes no parameter (path lengths)."""
    n = int(value)
    if not lo <= n <= hi:
        raise ValueError(f"{n} is outside {lo}..{hi}")
    return n


# For Cypher typed by a user or a model. The READ session is the real barrier; this adds
# what a read-only session still permits (LOAD CSV reaches files and the network,
# procedures reach further) and gives a clear message for writes.
_NOT_READ = re.compile(
    r"\b(MERGE|CREATE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|FOREACH|CALL|LOAD|GRANT|DENY|REVOKE|TERMINATE)\b"
    r"|\b(db|dbms|apoc|algo|gds)\s*\.",
    re.IGNORECASE,
)


def assert_read_query(query: str) -> None:
    """Raise PermissionError unless `query` is a plain read."""
    if "\\u" in query.lower():  # Cypher resolves unicode escapes before parsing: \u0053ET is SET
        raise PermissionError("unicode escapes are not allowed")
    bare = re.sub(r"/\*.*?\*/|//[^\n]*", " ", query, flags=re.DOTALL)
    for text in (query, bare):  # a keyword split by a comment, or a comment inside a string
        hit = _NOT_READ.search(text)
        if hit:
            raise PermissionError(f"{hit.group(0).strip().upper()} is not allowed in a read-only query")


class _ReadConnection(Neo4jConnection):
    """Every session is opened in READ mode, so the server refuses writes."""

    def execute(self, query, parameters=None):
        with self._connection.session(default_access_mode="READ") as session:
            session.run(query, parameters or {}).consume()

    def execute_and_fetch(self, query, parameters=None):
        with self._connection.session(default_access_mode="READ") as session:
            results = session.run(query, parameters or {})
            columns = results.keys()
            for result in results:
                yield {column: _convert_neo4j_value(result[column]) for column in columns}


class ReadOnlyNeo4j(Neo4j):
    def new_connection(self):
        return _ReadConnection(host=self._host, port=self._port, username=self._username,
                               password=self._password, encrypted=self._encrypted,
                               client_name=self._client_name)


def get_db(write: bool = False):
    """The graph, read-only unless the caller is one of the writers."""
    host = os.getenv("NEO4J_HOST", os.getenv("MEMGRAPH_HOST", "neo4j"))
    port = int(os.getenv("NEO4J_PORT", os.getenv("MEMGRAPH_PORT", "7687")))
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "graphalpha")
    encrypted = os.getenv("NEO4J_ENCRYPTED", "false").lower() in ("1", "true", "yes")

    if os.getenv("MEMGRAPH_ONLY", "").lower() in ("1", "true"):
        return Memgraph(host=host, port=port)

    cls = Neo4j if write else ReadOnlyNeo4j
    return cls(host=host, port=port, username=user, password=password, encrypted=encrypted)


__all__ = ["LABELS", "REL_TYPES", "ReadOnlyNeo4j", "assert_read_query", "bounded_int", "get_db", "label", "rel_type"]
