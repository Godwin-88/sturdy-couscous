"""Every name and every `self.method()` the programs use must exist.

Found on the running platform: `self._alpaca()` was called after the method had been removed, so no
broker fill was read and every cycle failed; `re.findall` was used in a file that never imported `re`.
"""

import ast
import builtins
import symtable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = [p for d in ("agent", "api", "common", "backtest", "evals") for p in sorted((ROOT / d).rglob("*.py")) if "tests" not in p.parts]
KNOWN = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__path__", "__class__", "WindowsError"}


def unknown_names(source: str, name: str = "x") -> set:
    top = symtable.symtable(source, name, "exec")
    if any(isinstance(n, ast.ImportFrom) and n.names[0].name == "*" for n in ast.walk(ast.parse(source))):
        return set()
    defined = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    found, todo = set(), [top]
    while todo:
        t = todo.pop()
        todo += t.get_children()
        for s in t.get_symbols():
            if s.is_declared_global() and s.is_assigned():
                defined.add(s.get_name())
            if s.is_referenced() and (s.is_global() or t is top and not s.is_assigned()):
                found.add(s.get_name())
    return found - defined - KNOWN


def classes(trees) -> dict:
    out = {}
    for tree in trees:
        for c in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            has = {n.name for n in c.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
            has |= {t.id for n in c.body if isinstance(n, (ast.Assign, ast.AnnAssign)) for t in ast.walk(n) if isinstance(t, ast.Name)}
            has |= {n.attr for n in ast.walk(c) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
            calls = {n.func.attr for n in ast.walk(c) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"}
            out.setdefault(c.name, []).append((has, calls, [b.id if isinstance(b, ast.Name) else None for b in c.bases]))
    return out


def missing_methods(known: dict) -> set:
    def has(name, seen=()):
        """All members with those of the bases; None when a base is not ours."""
        if name == "object":
            return set()
        if name not in known or name in seen:
            return None
        out = set()
        for own, _, bases in known[name]:
            up = [has(b, (*seen, name)) for b in bases]
            if None in up:
                return None
            out |= own.union(*up)
        return out
    return {f"{c}.{m}" for c, rows in known.items() if (all_ := has(c)) is not None for _, calls, _ in rows for m in calls - all_ if not m.startswith("__")}


def test_the_check_finds_both_mistakes():
    assert unknown_names("def f(t):\n    return re.findall('x', t)") == {"re"}
    assert unknown_names("import re\ndef f(t):\n    x = [re for y in t]\n    return x, len(t)") == set()
    bad = "class A:\n    def f(self): return self.g()\nclass B(A):\n    def g(self): return self.f()"
    assert missing_methods(classes([ast.parse(bad)])) == {"A.g"}


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_name_is_defined(path):
    assert unknown_names(path.read_text(), str(path)) == set()


def test_every_method_called_on_self_exists():
    assert missing_methods(classes([ast.parse(p.read_text()) for p in FILES])) == set()
