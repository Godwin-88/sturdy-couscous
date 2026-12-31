"""A fixed address must not be swallowed by one with a placeholder that was registered before it.

`/hypothesis/multiple-testing-correction` was answered by `/hypothesis/{hypothesis_id}`: always an error.
"""

import re


def hidden(routes) -> list:
    seen, out = [], []
    for r in routes:
        for method in getattr(r, "methods", None) or ():
            if "{" not in r.path:
                out += [f"{method} {r.path} is answered by {p}" for m, rx, p in seen if m == method and rx.fullmatch(r.path)]
            else:
                seen.append((method, r.path_regex, r.path))
    return out


def test_no_address_is_hidden_by_another():
    from main import app
    assert len(app.routes) > 100
    assert hidden(app.routes) == []


def test_the_check_finds_a_hidden_address():
    from types import SimpleNamespace as R
    a = R(path="/x/{id}", path_regex=re.compile("^/x/([^/]+)$"), methods={"GET"})
    b = R(path="/x/all", path_regex=None, methods={"GET"})
    assert hidden([a, b]) == ["GET /x/all is answered by /x/{id}"] and hidden([b, a]) == []
