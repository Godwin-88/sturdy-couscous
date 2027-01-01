"""The search for a page of theory and its measure (plan AIR2)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from agent import fe_tools, theory
from evals import retrieval

ROOT = Path(__file__).resolve().parents[1]


class Graph:
    def __init__(self, state="ONLINE", found=()):
        self.state, self.found, self.sent = state, found, []

    def execute_and_fetch(self, q, p=None):
        self.sent.append((q, p or {}))
        if q.startswith("SHOW INDEXES"):
            return [{"state": self.state}] if self.state else []
        if "queryNodes" in q:
            return [{"node": n, "score": 1.0} for n in self.found]
        if q == theory._BESIDE:
            return [{"formulas": [], "strategies": []}]
        return []


def use(monkeypatch, g):
    monkeypatch.setattr(theory, "get_db", lambda write=False: g)
    monkeypatch.setattr(theory, "_kept", None)


@pytest.mark.parametrize("state", [None, "POPULATING", "FAILED"])
def test_a_missing_index_is_an_error_and_never_an_empty_answer(monkeypatch, state):
    use(monkeypatch, Graph(state))
    with pytest.raises(theory.NoIndex):
        theory.search("gamma")
    got = fe_tools.graphrag("gamma")
    assert not got["ok"] and "index" in got["error"]


def test_nothing_found_is_said(monkeypatch):
    use(monkeypatch, Graph())
    assert theory.search("gamma")["pages"] == [] and "no page of theory fits" in fe_tools.graphrag("gamma")["error"]


def test_a_question_cannot_become_a_command_of_the_index(monkeypatch):
    g = Graph()
    use(monkeypatch, g)
    theory.search('What is (gamma) && name:"x" ~2 + [a TO b] \\ / ?')
    [(_, p)] = [x for x in g.sent if "queryNodes" in x[0]]
    assert not set(p["q"]) & set('+-&|!(){}[]^"~*?:\\/') and "gamma" in p["q"]


def test_a_principle_a_concept_and_a_section_are_pages(monkeypatch):
    use(monkeypatch, Graph(found=[{"id": "T26", "definition": "Delta hedging fails through curvature", "book": "Hull", "place": "ch. 18"}, {"name": "Gamma Scalping", "definition": "x", "source_book": "Sinclair"},
                                  {"book": "hull", "chapter": "18", "title": "Gamma", "body": "text"}]))
    a, b, c = theory.search("gamma")["pages"]
    assert (a["id"], a["kind"], a["place"]) == ("T26", "principle", "ch. 18") and (b["id"], b["kind"], b["book"]) == ("Gamma Scalping", "concept", "Sinclair") and c["kind"] == "section"


def test_fusion_is_the_sum_of_one_over_sixty_plus_place():
    """Cormack, Clarke & Buettcher (2009): second in both lists (2/62) beats first in one (1/61)."""
    assert theory.fused([["a", "b"], ["c", "b"]])[0] == "b"


def test_the_measures_by_hand():
    """Manning, Raghavan & Schütze, ch. 8: right pages at places 1 and 3 give (1/1 + 2/3)/2; none gives 0."""
    got = retrieval.measure(lambda q: {"q1": ["a", "x", "b"], "q2": ["x", "y"]}[q], [("q1", ["a", "b"]), ("q2", ["z"])])
    assert got["recall"] == 0.5 and got["mrr"] == 0.5 and got["map"] == pytest.approx((5 / 6) / 2) and got["precision"] == pytest.approx(2 / 8 / 2)
    assert got["error"] == pytest.approx(math.sqrt(0.125)) and got["lost"] == ["q2"]


def test_the_chat_may_cite_only_above_eighty_percent(monkeypatch):
    kept = theory.measured()
    assert kept["questions"] >= 100 and theory.may_cite() is (kept["recall"] >= 0.80)
    for r, may in ((0.79, False), (0.80, True)):
        monkeypatch.setattr(theory, "measured", lambda r=r: {"recall": r})
        assert theory.may_cite() is may


def test_every_question_of_the_measure_has_a_principle_that_exists():
    ids = (ROOT / "graph" / "schema" / "tenets.cypher").read_text()
    cases = json.loads(retrieval.CASES.read_text())
    assert len(cases) == 60 and all(f"id: '{t}'" in ids for _, right in cases for t in right)


def test_the_search_index_is_made_by_the_graph_files_as_by_the_program():
    squeeze = lambda s: " ".join(s.split())  # noqa: E731
    assert squeeze(theory._CREATE) in squeeze((ROOT / "graph" / "schema" / "figures.cypher").read_text())


def test_the_screen_knows_which_figures_have_a_reason():
    import re
    figures = re.findall(r"\{term: '([^']+)'", (ROOT / "graph" / "schema" / "figures.cypher").read_text())
    listed = json.loads(re.search(r"REASONS = new Set\((\[.*?\])\)", (ROOT / "frontend" / "src" / "lib" / "glossary.ts").read_text())[1])
    assert sorted(listed) == sorted(figures)
