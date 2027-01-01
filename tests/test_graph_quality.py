"""The knowledge graph passes an examination at each build (plan GDR2, GDR1). It reads the files that load the graph, no database."""

import collections
import json
import re
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "master.cypher", *sorted((ROOT / "graph" / "schema").glob("*_extension.cypher")), ROOT / "graph" / "schema" / "figures.cypher"]
INSIDE = r"(?:[^{}'\"]|'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")*"          # of braces: a text may hold braces of its own
TEXT = r"(?:'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\")"


def statements():
    """Each statement of the files without its comments, split at the semicolons that stand outside of quotes."""
    return statements_of("\n".join(f.read_text() for f in FILES))


def statements_of(text):
    out, now, quote = [], [], None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            now.append(c)
            if c == "\\":
                now.append(text[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif text.startswith("//", i):
            i = text.find("\n", i)
            if i < 0:
                break
            continue
        elif c == ";":
            out.append("".join(now).strip())
            now = []
        else:
            quote = c if c in "'\"`" else None
            now.append(c)
        i += 1
    return [s for s in out if s]


class Graph:
    """Nodes by (label, key) with their properties, and links, as the files would make them."""

    def __init__(self, of):
        self.nodes, self.links, self.asked = {}, collections.Counter(), []
        for s in of:
            names, gone = {}, re.search(r"\bDELETE\b", s)
            listed = re.search(r"^UNWIND\s*\[(.*)\]\s*AS\s+(\w+)\s+MERGE\s*\(\s*\w+\s*:\s*(\w+)\s*\{\s*(\w+)\s*:\s*\2\.\w+\s*\}", s, re.S)
            for props in re.findall(r"\{(" + INSIDE + r")\}", listed[1]) if listed else ():
                got = {k: (a or b).replace("\\'", "'") for k, a, b in re.findall(r"(\w+)\s*:\s*" + TEXT, props)}
                self.nodes.setdefault((listed[3], got[listed[4]]), {}).update(got)
            for var, label, props in re.findall(r"\(\s*(\w*)\s*:\s*`?(\w+)`?\s*(?:\{(" + INSIDE + r")\})?\s*\)", s):
                got = {k: (a or b).replace("\\'", "'") for k, a, b in re.findall(r"(\w+)\s*:\s*" + TEXT, props)}
                key = got.get("name") or got.get("id") or got.get("title")
                if key is None:
                    continue
                node = (label, key)
                if var:
                    names[var] = node
                # Only a MERGE of the node itself makes it; a MATCH of one that is not there does nothing, and says nothing.
                if re.search(r"MERGE\s*\(\s*\w*\s*:\s*`?" + label + r"`?\s*\{" + INSIDE + r"\}\s*\)\s*(?!-|<|\s)", s):
                    self.nodes.setdefault(node, {}).update(got)
                elif not gone:
                    self.asked.append(node)
            for var, props in re.findall(r"SET\s+(\w+)\s*\+=\s*\{(" + INSIDE + r")\}", s):
                if names.get(var) in self.nodes:
                    self.nodes[names[var]].update({k: a or b for k, a, b in re.findall(r"(\w+)\s*:\s*" + TEXT, props)})
            for var, k, a, b, rest in re.findall(r"(\w+)\.`?(\w+)`?\s*=\s*(?:coalesce\([\w.]+,\s*)?(?:" + TEXT + r"|(true|false|\[[^\]]*\]|[-\d.eE]+))", s):
                if var in names and names[var] in self.nodes:
                    self.nodes[names[var]][k] = a or b or rest
            at = lambda t: names.get(t) or self._inline(t)
            for a, rel, b in re.findall(r"\(([^()]*)\)\s*-\s*\[\s*\w*\s*:\s*(\w+)[^\]]*\]\s*->\s*\(([^()]*)\)", s):
                x, y = at(a.strip()), at(b.strip())
                if x and y and gone:
                    self.links.pop((x, rel, y), None)
                elif x and y:
                    self.links[(x, rel, y)] += 1
            for a, rel, b in re.findall(r"\(([^()]*)\)\s*<-\s*\[\s*\w*\s*:\s*(\w+)[^\]]*\]\s*-\s*\(([^()]*)\)", s):
                x, y = at(a.strip()), at(b.strip())
                if x and y and not gone:
                    self.links[(y, rel, x)] += 1

    @staticmethod
    def _inline(t):
        m = re.match(r"\w*\s*:\s*`?(\w+)`?\s*\{\s*(?:name|id|title)\s*:\s*" + TEXT, t)
        return (m[1], (m[2] or m[3]).replace("\\'", "'")) if m else None

    def of(self, label):
        return {k[1]: v for k, v in self.nodes.items() if k[0] == label}

    def out(self, node, rel):
        return [b for (a, r, b) in self.links if a == node and r == rel]

    def into(self, node, rel):
        return [a for (a, r, b) in self.links if b == node and r == rel]


@pytest.fixture(scope="module")
def graph():
    return Graph(statements())


def circles(links):
    """Groups of nodes that lead back to themselves (Tarjan)."""
    to = collections.defaultdict(set)
    for a, b in links:
        to[a].add(b)
    at, low, stack, on, out = {}, {}, [], set(), []
    for root in list(to):
        if root in at:
            continue
        work = [(root, iter(sorted(to[root])))]
        at[root] = low[root] = len(at)
        stack.append(root)
        on.add(root)
        while work:
            v, rest = work[-1]
            for w in rest:
                if w not in at:
                    at[w] = low[w] = len(at)
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(sorted(to[w]))))
                    break
                if w in on:
                    low[v] = min(low[v], at[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == at[v]:
                    group = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        group.append(w)
                        if w == v:
                            break
                    if len(group) > 1 or v in to[v]:
                        out.append(sorted(group))
    return out


def computable(f):
    return bool(f.get("engine_function") or f.get("rule"))


def test_the_examination_finds_what_is_wrong():
    g = Graph(["MERGE (c:Concept {name: 'A'})", "MERGE (c:Concept {name: 'B'})", "MATCH (a:Concept {name: 'A'}), (b:Concept {name: 'B'}) MERGE (a)-[:PREREQ_OF]->(b)", "MATCH (a:Concept {name: 'B'}), (b:Concept {name: 'A'}) MERGE (a)-[:PREREQ_OF]->(b)",
               "MERGE (s:Strategy {name: 'S'}) SET s.status = 'active', s.idea_only = true"])
    assert circles([(a[1], b[1]) for a, r, b in g.links if r == "PREREQ_OF"]) == [["A", "B"]] and g.of("Strategy")["S"] == {"name": "S", "status": "active", "idea_only": "true"}


def test_learning_has_no_circles(graph):
    assert len([1 for _, r, _ in graph.links if r == "PREREQ_OF"]) > 400
    found = circles([(a[1], b[1]) for a, r, b in graph.links if r == "PREREQ_OF"])
    assert not found, found


def test_every_active_strategy_can_be_worked_out_or_is_only_an_idea(graph):
    formulas, wrong = graph.of("Formula"), {}
    assert len(graph.of("Strategy")) >= 50
    for s, v in graph.of("Strategy").items():
        node = ("Strategy", s)
        if v.get("status") != "active" or v.get("idea_only") == "true":
            continue
        lacks = [what for what, ok in (("a regime", graph.out(node, "ACTIVATED_BY")), ("a source concept", graph.out(node, "DERIVED_FROM")),
                                       ("a computable formula", any(computable(formulas.get(f[1], {})) for f in graph.out(node, "HAS_FORMULA")))) if not ok]
        if lacks:
            wrong[s] = lacks
    assert not wrong, wrong


def plain(name):
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", name.replace("β", "beta").replace("α", "alpha").lower()).encode("ascii", "ignore").decode())


def test_no_two_nodes_have_the_same_name(graph):
    twice = collections.defaultdict(set)
    for label, key in graph.nodes:
        if label in ("Concept", "Strategy", "Formula", "Regime"):
            twice[(label, plain(key))].add(key)
    assert not {k: v for k, v in twice.items() if len(v) > 1}


def test_every_link_finds_its_nodes(graph):
    """A link to a name that no node has is silently not made: 30 were lost so."""
    assert not {n for n in graph.asked if n not in graph.nodes}


def test_every_concept_has_a_source(graph):
    bare = [c for c, v in graph.of("Concept").items() if not (v.get("source") or v.get("source_book") or graph.into(("Concept", c), "HAS_CONCEPT"))]
    assert not bare, (len(bare), bare)


def test_links_are_of_known_kinds(graph):
    from common.graph import REL_TYPES
    assert not {r for _, r, _ in graph.links} - set(REL_TYPES)


def test_the_most_linked_nodes_are_known(graph):
    """A node that everything hangs on is mostly a mistake in the files: the ten largest are listed for whoever reads the log."""
    n = collections.Counter()
    for a, _, b in graph.links:
        n[a] += 1
        n[b] += 1
    top = n.most_common(10)
    print("most links:", ", ".join(f"{k[1]} {v}" for k, v in top))
    assert top[0][1] < 0.1 * len(graph.links), top


def test_every_formula_that_the_engine_works_out_gives_its_published_value(graph):
    from agent.trading import formulas
    of = {k: {a: (float(b) if a in ("test_value", "test_within", "full_score") else b) for a, b in v.items()} for k, v in graph.of("Formula").items()}
    got = formulas.census({**v, "id": k} for k, v in of.items())
    faulty = {k: why for k, why in got["not"].items() if "reading only" not in why}
    assert not faulty, faulty
    assert len(got["computable"]) >= 20, got["computable"]                         # plan GDR1
    assert all(of[k].get("units") and of[k].get("source") for k in got["computable"])
    speaking = {k for k, v in of.items() if v.get("speaks") == "true"}
    assert speaking and speaking <= set(got["computable"]) and all(graph.into(("Formula", k), "HAS_FORMULA") for k in speaking)


def test_lag_is_a_lag():
    """`P_t-20` was read as "the price minus 20": −20.06 instead of −3.2% (plan GD2)."""
    from agent.trading import formulas
    price = [100.0] + [97.0] * 19 + [96.8]
    assert formulas.value({"rule": "price / lag(price, 20) - 1"}, {"price": price}) == pytest.approx(-0.032, abs=1e-12)
    for text in ("__import__('os').getcwd()", "price ** 2", "P_t-20", "price[0]", "max(price)"):
        with pytest.raises(formulas.NotComputable):
            formulas.value({"rule": text}, {"price": price})


def test_the_principles_in_the_graph_are_those_of_the_plan():
    """Plan NR6: one source of truth. After a change of the plan: python scripts/tenets.py > graph/schema/tenets.cypher"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("tenets", ROOT / "scripts" / "tenets.py")
    tenets = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tenets)
    plan = (ROOT / "docs" / "p12_quant_upgrade_plan.md").read_text()
    got = tenets.tenets(plan)
    assert [t["id"] for t in got if t["id"][0] == "T"] == [f"T{i}" for i in range(1, 191)] and len(got) == 195
    assert all(t["says"] and t["book"] and t["place"] for t in got)
    assert (ROOT / "graph" / "schema" / "tenets.cypher").read_text() == tenets.cypher(plan)


def test_every_figure_leads_to_a_principle_and_its_page(graph):
    """Plan NR6: value at risk, confidence, hedge band and cost each open their principle, formula and book page."""
    text = (ROOT / "graph" / "schema" / "figures.cypher").read_text()
    words = {w.lower() for w in re.findall(r'^  "([^"]+)": e\(', (ROOT / "frontend" / "src" / "lib" / "glossary.ts").read_text(), re.M)}
    principles = graph_of_tenets()
    rows = re.findall(r"\{term: '([^']+)', tenets: \[([^\]]*)\], formulas: \[([^\]]*)\]\}", text)
    assert len(rows) == text.count("{term: '") and len(rows) >= 30
    for term, tenets, formulas in rows:
        assert term in words, f"{term!r} is not a word of the interface"
        for t in re.findall(r"'([^']+)'", tenets):
            assert principles[t]["book"], (term, t)
        for f in re.findall(r"'([^']+)'", formulas):
            assert f in graph.of("Formula"), (term, f)
    with_formula = {t for t, _, f in rows if f}
    assert {"loss on a bad day", "p(skill)", "hedge band", "expected cost"} <= with_formula


def graph_of_tenets():
    return Graph([s for s in statements_of((ROOT / "graph" / "schema" / "tenets.cypher").read_text())]).of("Tenet")
