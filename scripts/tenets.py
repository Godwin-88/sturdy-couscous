"""The principles of docs/p12_quant_upgrade_plan.md as graph nodes (plan NR6): `python scripts/tenets.py > graph/schema/tenets.cypher`.

One source of truth: the plan. tests/test_graph_quality.py fails when the file and the plan differ."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROW = re.compile(r"^\| (?:\*\*)?(T\d+)(?:\*\*)? \| (.*) \|\s*$")


HEAD = """// The principles of docs/p12_quant_upgrade_plan.md. Written by scripts/tenets.py: change the plan, not this file.
CREATE CONSTRAINT tenet_id IF NOT EXISTS FOR (t:Tenet) REQUIRE t.id IS UNIQUE;
UNWIND [
"""
TAIL = """
] AS r
MERGE (t:Tenet {id: r.id})
SET t.definition = r.says, t.here = r.here, t.book = r.book, t.place = r.place;
"""


def plain(s: str) -> str:
    return re.sub(r"\*\*|`|(?<!\w)\*|\*(?!\w)", "", s).strip()


def tenets(text: str) -> list:
    out, book = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            m = re.match(r"## \d+\. Book \d+: (.*)", line)
            book = plain(m[1]) if m else None
            pricers = line.startswith("## Appendix A")
            continue
        m = ROW.match(line)
        if m and book:
            cells = [plain(c) for c in m[2].split(" | ")]
            n = int(m[1][1:])
            where, says, here = cells[:3] if n <= 60 else (cells[1], cells[0], cells[2])
            out.append({"id": m[1], "says": says, "place": where, "here": here, "book": book})
        elif out and pricers and (p := re.match(r"^\| \*\*([^*]+)\*\* \(`([^)]*)`\) \| (.*) \|\s*$", line)):
            why, proof, stops = [plain(c) for c in p[3].split(" | ")][:3]
            out.append({"id": "A-" + re.sub(r"\W+", "-", p[1].lower()).strip("-"), "says": f"{p[1]} is correct: {why}", "place": "Appendix A", "here": f"Proven by: {proof}. It stops at: {stops}",
                        "book": "Upgrade plan, after Baxter & Rennie, Financial Calculus"})
    return out


def cypher(text: str) -> str:
    q = lambda s: "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"  # noqa: E731
    rows = ["  {" + ", ".join(f"{k}: {q(r[k])}" for k in ("id", "says", "here", "book", "place")) + "}" for r in tenets(text)]
    return HEAD + ",\n".join(rows) + TAIL


if __name__ == "__main__":
    print(cypher((ROOT / "docs/p12_quant_upgrade_plan.md").read_text()), end="")
