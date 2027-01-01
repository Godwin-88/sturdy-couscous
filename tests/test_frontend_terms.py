"""Every explained word has all four explanations, and every page tells what it is for."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"
GLOSSARY = (SRC / "lib" / "glossary.ts").read_text()
WORDS, PAGES = GLOSSARY[GLOSSARY.index("const WORDS"):GLOSSARY.index("const PAGES")], GLOSSARY[GLOSSARY.index("const PAGES"):]
KNOWN = set(re.findall(r'^  "([^"]+)": e\(', WORDS, re.M)) | set(re.findall(r'"([^"]+)": "', WORDS[WORDS.index("const same"):]))


def test_every_marked_word_is_explained():
    missing = []
    for f in (SRC / "components").rglob("*.tsx"):
        s = f.read_text()
        used = re.findall(r"<Term>([^<{]+)</Term>", s) + re.findall(r'<Term id="([^"]+)"', s)
        for tag in re.findall(r"<(?:Stat|Block)\b[^>]*", s):
            name = re.search(r'\bid="([^"]+)"', tag) or re.search(r'\b(?:label|title)="([^"]+)"', tag)
            used += [name.group(1)] if name else []
        missing += [f"{f.name}: {w}" for w in used if w.strip().lower() not in KNOWN]
    assert not missing, f"add these to frontend/src/lib/glossary.ts: {missing}"


def test_every_entry_speaks_to_four_readers():
    for line in re.findall(r"^  (?:\"[^\"]+\"|\w+): e\((?:.|\n)*?\),$", GLOSSARY, re.M):
        texts = re.findall(r'"((?:[^"\\]|\\.)*)"', line.split("e(", 1)[1])
        assert len(texts) in (4, 5) and all(len(t) > 3 for t in texts), line[:80]


def test_every_page_says_what_it_is_for():
    nav = (SRC / "lib" / "nav.ts").read_text()
    places = set(re.findall(r'\bpath: "([a-z/]+)"', nav))
    guided = {a or b for a, b in re.findall(r'^  (?:"([a-z/]+)"|([a-z]+)): e\(', PAGES, re.M)}
    assert places and places <= guided, places - guided


def test_known_words_carry_their_explanation():
    """A heading or column whose word is in the glossary is wrapped in <Term>; pages still to be reworked are listed."""
    old = {"AnalyticsPanel.tsx", "CreditDashboard.tsx", "PortfolioTab.tsx", "StressTab.tsx", "GovernanceTab.tsx"}
    bare = [f"{f.name}: {w}" for f in (SRC / "components").rglob("*.tsx") if f.name not in old
            for _, w in re.findall(r"<(th|dt|h2|h3)\b[^<]*>([^<>{}]+)</\1>", f.read_text()) if w.strip().lower() in KNOWN]
    assert not bare, bare


def test_every_chart_type_is_explained():
    """Each chart of the Workspace has its information mark with four texts (frontend/src/lib/chartInfo.ts)."""
    info = (SRC / "lib" / "chartInfo.ts").read_text()
    types = info[info.index("const TYPES"):info.index("const GREEK")]
    have = {a or b: re.findall(r'"((?:[^"\\]|\\.)*)"', body) for a, b, body in re.findall(r'^  (?:"([a-z-]+)"|([a-z]+)): e\((.+)\),$', types, re.M)}
    catalog = (SRC.parents[1] / "api" / "routes" / "charts.py").read_text()
    ids = set(re.findall(r'dict\(id="([a-z-]+)", code=', catalog))
    assert ids and ids == set(have), ids ^ set(have)
    assert all(len(t) == 4 and all(len(x) > 20 for x in t) for t in have.values())
