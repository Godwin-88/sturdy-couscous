"""The agent container holds the contents of agent/ directly in /app, so no package is named `agent` there
(plan OER1): an import of `agent.x` without a way out fails only in production."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "agent"
FILES = [p for p in AGENT.rglob("*.py") if "__pycache__" not in p.parts]


def _from_agent(node) -> bool:
    return (isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "agent"
            or isinstance(node, ast.Import) and any(a.name.split(".")[0] == "agent" for a in node.names))


def unguarded(tree) -> list:
    """Lines that import from `agent` where no surrounding `try` offers another import."""
    bad = []

    def walk(node, safe):
        if _from_agent(node) and not safe:
            bad.append(node.lineno)
        if isinstance(node, ast.Try):
            def own(nodes):  # an import by the plain name
                return any(isinstance(n, (ast.Import, ast.ImportFrom)) and not _from_agent(n) for x in nodes for n in ast.walk(x))
            for child in node.body:
                walk(child, own(node.handlers))
            for child in node.handlers:  # plain name first, `agent.` as the way out
                walk(child, own(node.body))
            for child in [*node.orelse, *node.finalbody]:
                walk(child, safe)
            return
        for child in ast.iter_child_nodes(node):
            walk(child, safe)

    walk(tree, False)
    return bad


def test_every_import_of_the_agent_package_has_a_way_out():
    bad = {str(p.relative_to(ROOT)): lines for p in FILES if (lines := unguarded(ast.parse(p.read_text())))}
    assert not bad, f"these fail in the agent container: {bad}"


def test_the_check_sees_a_bare_import():
    assert unguarded(ast.parse("try:\n    from agent.x import y\nexcept Exception:\n    pass")) == [2]
    assert unguarded(ast.parse("try:\n    from agent.x import y\nexcept ImportError:\n    from x import y")) == []


@pytest.mark.parametrize("module", ["execution_agent", "hedge_agent", "fund_attestation", "trading.comparison"])
def test_modules_start_in_the_containers_layout(module, tmp_path):
    """Same folders as docker-compose: agent/ is the working folder, common/ beside its files."""
    for p in AGENT.iterdir():
        (tmp_path / p.name).symlink_to(p)
    if not (tmp_path / "common").exists():
        (tmp_path / "common").symlink_to(ROOT / "common")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), *[p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep)
                                                                       if p and not Path(p).resolve().is_relative_to(ROOT)]])}
    code = (f"import importlib, importlib.util as u; assert u.find_spec('agent') is None, 'not the container layout'; "
            f"importlib.import_module({module!r})")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
