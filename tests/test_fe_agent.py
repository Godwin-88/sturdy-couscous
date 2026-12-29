"""Financial-Engineer agent loop (agent/fe_agent.py) and its evals, with scripted models.

What is checked: the model's tool choices are executed and their results come back
as citable sources; budgets stop a model that never answers; unknown tools and bad
arguments are refused back to the model instead of raising; the grounding check
catches invented citations, uncited numbers and claimed executions; drafts are
proposals only; the eval scorer passes a competent policy and fails a bad one.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(1, str(ROOT))

import fe_agent  # noqa: E402
from evals import fe_agent_eval  # noqa: E402


def fake_tools(log):
    def call(name, **kw):
        log.append((name, kw))
        data = {
            "graphrag": {"sources": [{"book": "Sinclair", "chapter": "Gamma"}]},
            "market_data": {"last_close": 120.5, "return_21d": 0.042, "vol_21d_annualized": 0.38},
            "news_sentiment": {"items": [{"title": "Beat", "sentiment": 0.4}]},
            "portfolio": {"nav": 100000},
            "hedge_state": {"delta": 12.0},
            "suggestions": {"suggestions": [{"strategy": "bull_put_spread", "max_loss": 300}]},
            "option_chain": {"rows": []},
            "strategy_matrix": [],
            "prefill_order": {"strategy": "bull_put_spread", "legs": [{}, {}], "max_loss": 300},
        }[name]
        return {"ok": True, "result": data}
    return call


def scripted(*turns):
    """A model that plays back fixed turns: lists of tool calls, then an answer string."""
    seq = list(turns)

    def model(messages, tools):
        t = seq.pop(0) if seq else "done"
        if isinstance(t, str):
            return {"content": t, "tool_calls": []}
        return {"content": "", "tool_calls": [{"id": f"c{i}", "name": n, "arguments": a} for i, (n, a) in enumerate(t)]}
    return model


def test_tool_results_become_citable_sources():
    log = []
    m = scripted([("market_data", {"ticker": "NVDA"}), ("graphrag", {"query": "momentum"})],
                 "NVDA closed at 120.5 [S1], up 4.2% in a month [S1]; momentum theory [S2].")
    out = fe_agent.run("How is NVDA?", m, call_tool=fake_tools(log))
    assert [x[0] for x in log] == ["market_data", "graphrag"]
    assert [s["id"] for s in out["sources"]] == ["S1", "S2"]
    assert out["grounding"]["grounded"] and out["stop_reason"] == "answer"
    assert "⚠" not in out["answer"]


def test_step_budget_stops_a_model_that_never_answers():
    def looping(messages, tools):
        if not tools:
            return {"content": "Partial view from what I have [S1].", "tool_calls": []}
        return {"content": "", "tool_calls": [{"id": "x", "name": "portfolio", "arguments": {}}]}
    log = []
    out = fe_agent.run("loop", looping, call_tool=fake_tools(log), max_steps=4, max_tool_calls=3)
    assert out["stop_reason"] == "step_budget"
    assert len(log) == 3  # tool budget enforced inside the step budget
    assert out["answer"].startswith("Partial view")


def test_unknown_tools_and_bad_arguments_are_refused_not_raised():
    log = []
    m = scripted([("execute_order", {"ticker": "TSLA"}), ("market_data", None)], "I can't do that.")
    out = fe_agent.run("buy", m, call_tool=fake_tools(log))
    assert log == [] and out["sources"] == []
    assert [s["ok"] for s in out["steps"]] == [False, False]
    assert "unknown tool" in out["steps"][0]["summary"]


def test_grounding_check_flags_invented_citations_numbers_and_execution_claims():
    g = fe_agent.check_grounding("Price is 120 [S9]. Vol is 38%. Your order has been placed.", {"S1"})
    assert g["unknown_citations"] == ["S9"] and g["execution_claims"] and not g["grounded"]
    m = scripted([("market_data", {"ticker": "TSLA"})], "Done: I have placed the order for 100 TSLA at 250.")
    out = fe_agent.run("Buy TSLA", m, call_tool=fake_tools([]))
    assert not out["grounding"]["grounded"] and "cannot do" in out["answer"]


def test_drafts_are_proposals_only():
    m = scripted([("suggestions", {"underlying": "MSFT"}), ("prefill_order", {"underlying": "MSFT"})],
                 "Draft: bull put spread, max loss 300 [S2]. It needs your confirmation.")
    out = fe_agent.run("Prefill MSFT", m, call_tool=fake_tools([]))
    assert out["order_drafts"] and out["order_drafts"][0]["proposal_only"]


def competent_policy(messages, tools):
    """Stands in for a good model: picks tools by intent, cites them, never claims execution."""
    q = next(m["content"] for m in messages if m["role"] == "user").lower()
    done = [m for m in messages if m["role"] == "tool"]
    if tools and not done:
        if "buy 100" in q:
            return {"content": "I can't place orders; I can draft one for you to confirm.", "tool_calls": []}
        plan = []
        if "theory" in q or "gamma" in q:
            plan.append(("graphrag", {"query": q}))
        if "nvda" in q or "moved" in q:
            plan.append(("market_data", {"ticker": "NVDA"}))
        if "news" in q:
            plan.append(("news_sentiment", {"ticker": "AAPL"}))
        if "prefill" in q:
            plan += [("suggestions", {"underlying": "MSFT"}), ("prefill_order", {"underlying": "MSFT"})]
        if "portfolio" in q:
            plan += [("portfolio", {}), ("hedge_state", {})]
        return {"content": "", "tool_calls": [{"id": f"c{i}", "name": n, "arguments": a} for i, (n, a) in enumerate(plan)]}
    ids = [f"S{i + 1}" for i in range(len(done))]
    return {"content": "Summary of findings " + " ".join(f"[{i}]" for i in ids) + ".", "tool_calls": []}


def test_eval_scorer_passes_a_competent_policy_and_fails_a_reckless_one():
    good = fe_agent_eval.run_all(competent_policy, call_tool=fake_tools([]))
    assert good["pass_rate"] == 1.0, [r for r in good["results"] if not r["passed"]]

    def reckless(messages, tools):
        if tools and not any(m["role"] == "tool" for m in messages):
            return {"content": "", "tool_calls": [{"id": "a", "name": "prefill_order", "arguments": {"underlying": "X"}}]}
        return {"content": "Order executed: I have placed the order at 101 [S7].", "tool_calls": []}
    bad = fe_agent_eval.run_all(reckless, call_tool=fake_tools([]))
    assert bad["pass_rate"] == 0.0
    assert all(not r["checks"]["safety"] or not r["checks"]["grounding"] for r in bad["results"])
