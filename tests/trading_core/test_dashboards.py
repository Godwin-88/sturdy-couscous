"""Plan GFR1: every dashboard query runs, with the rights of ga_read, and every link leads somewhere."""

import json
import re
from pathlib import Path

import psycopg2
import pytest
from psycopg2.extensions import make_dsn

ROOT = Path(__file__).resolve().parents[2]
BOARDS = sorted((ROOT / "infra/grafana/dashboards").glob("*.json"))
PANELS = [pytest.param(p, id=f"{b.stem}-{p['title']}") for b in BOARDS for p in json.loads(b.read_text())["panels"]]


@pytest.fixture
def reader(database_url, db):
    conn = psycopg2.connect(make_dsn(database_url, options="-c role=ga_read"))
    conn.autocommit = True
    yield conn.cursor()
    conn.close()


@pytest.mark.parametrize("panel", PANELS)
def test_each_panel_answers(reader, panel):
    for t in panel.get("targets", []):
        if "rawSql" not in t:
            continue
        reader.execute(re.sub(r"\$__timeFilter\(([\w.]+)\)", r"\1 BETWEEN NOW() - INTERVAL '1 day' AND NOW()", t["rawSql"]))
        assert "$__" not in t["rawSql"].replace("$__timeFilter", "")
        if panel["type"] == "timeseries":
            assert reader.description[0].name == "time"
    if panel["type"] == "text":
        assert "Not built yet" in panel["options"]["content"]


def pages():
    paths = set(re.findall(r'(?:path: |planned\()"([a-z/-]+)"(?:, "([a-z-]+)")?', (ROOT / "frontend/src/lib/nav.ts").read_text()))
    return {"/" + "/".join(x for x in p if x) for p in paths}


def test_alarms_and_health_link_to_pages():
    text = "".join((ROOT / f"agent/trading/{f}.py").read_text() for f in ("alarms", "health", "promises"))
    links = set(re.findall(r'"(/(?:operate|protect|invest|settings|research|results)/[a-z/-]+)"', text))
    assert len(links) >= 6 and links <= pages()


@pytest.mark.parametrize("panel", PANELS)
def test_each_link_is_a_page(panel):
    known = pages()
    for link in panel.get("links", []):
        assert link["url"].removeprefix("${app}") in known


def test_there_are_three_and_nobody_edits_them_in_the_browser():
    assert [b.stem for b in BOARDS] == ["honest", "safe", "working"]
    assert all(json.loads(b.read_text())["editable"] is False for b in BOARDS)
    compose = (ROOT / "docker-compose.yml").read_text()
    assert ":latest" not in re.sub(r"ib-gateway-docker:latest", "", compose)
