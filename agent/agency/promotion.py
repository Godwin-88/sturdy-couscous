"""Strategy promotion shadow → paper → live, decided by the Rust engine.

López de Prado (AFML ch. 14), Bailey & López de Prado (2014): a track record
earns autonomy only if its Sharpe survives deflation for every trial ever run.
The trial count is every distinct signal source ever scored plus every logged
hypothesis test (`hypothesis_test_log`) plus every variant of a backtest (`trial_log`), so testing many ideas raises the bar
for each of them. The request and decision are stored; replay must agree.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional

from common import clock

from . import config, store
from .combiner import _quant


def _plans():
    from .step import _trading
    return _trading("loss_plan")


def _monitor():
    from .step import _trading
    return _trading("monitor")


def decide(req: Dict[str, Any]) -> Dict[str, Any]:
    """The engine's rule, and above it the plan's (TUR4): no real money without a loss plan written before."""
    d = _quant().alpha.promotion({k: v for k, v in req.items() if k != "loss_plan"})
    if d["approved"] and req.get("requested") == "live" and req.get("current") != "live" and req.get("loss_plan") is False:
        return {**d, "approved": False, "reason": "it has no loss plan: write down first where it is halved and stopped"}
    return d


def n_trials(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(DISTINCT source) FROM signal_outcomes WHERE source <> 'ensemble'")
        sources = cur.fetchone()[0] or 0
        cur.execute("SELECT to_regclass('hypothesis_test_log') IS NOT NULL")
        tests = 0
        if cur.fetchone()[0]:
            cur.execute("SELECT COUNT(*) FROM hypothesis_test_log")
            tests = cur.fetchone()[0] or 0
        cur.execute("SELECT count(*) FROM trial_log")          # every variant ever tested on the past, the abandoned ones too (CR2)
        variants = cur.fetchone()[0]
    return max(1, int(sources) + int(tests) + int(variants))


def current_status(conn, strategy: str) -> str:
    return store.statuses(conn).get(strategy, config.DEFAULT_STATUS)


def build_request(conn, strategy: str, requested: str, thresholds: Optional[Dict[str, Any]] = None) -> dict:
    req = {
        "strategy": strategy,
        "current": current_status(conn, strategy),
        "requested": requested,
        "returns": store.track_record(conn, strategy),
        "n_trials": n_trials(conn),
        "rules": 2,
        "sells_options": strategy in config.OPTION_SELLERS,
        "first_pass_at": first_pass(conn, strategy, requested),
        "loss_plan": _plans().current(conn, strategy) is not None,
    }
    th = dict(thresholds or {})
    th.setdefault("label_horizon", 1)  # the record holds one figure per non-overlapping holding period
    req["thresholds"] = th
    return req


def first_pass(conn, strategy: str, requested: str) -> Optional[int]:
    """Length of the record when a strategy with rare large losses first passed this step.

    It counts only since the strategy last changed status: after a demotion both passes
    are due again.
    """
    with conn.cursor() as cur:
        cur.execute(
            """SELECT jsonb_array_length(request->'returns') FROM strategy_promotions p
               WHERE strategy = %s AND requested = %s AND decision->'rare_loss'->>'first_pass' = 'true'
                 AND id > COALESCE((SELECT MAX(id) FROM strategy_promotions
                                    WHERE strategy = p.strategy AND approved AND requested <> current_status), 0)
               ORDER BY id LIMIT 1""", (strategy, requested))
        row = cur.fetchone()
    return int(row[0]) if row else None


def decide_and_apply(conn, strategy: str, requested: str, who: str,
                     thresholds: Optional[Dict[str, Any]] = None) -> dict:
    """Run the promotion decision, store it, and change the status only if approved."""
    q = _quant()
    req = build_request(conn, strategy, requested, thresholds)
    d = decide(req)
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO strategy_promotions (strategy, current_status, requested, approved, reason, request,
                                                decision, engine_version, requested_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (strategy, req["current"], requested, d["approved"], d["reason"], json.dumps(req),
             json.dumps(d), q.engine_version(), who),
        )
        decision_id = cur.fetchone()[0]
        if d["approved"] and requested != req["current"]:
            cur.execute(
                """INSERT INTO strategy_status (strategy, status, changed_by, decision_id) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (strategy) DO UPDATE SET status = EXCLUDED.status, changed_by = EXCLUDED.changed_by,
                       changed_at = NOW(), decision_id = EXCLUDED.decision_id""",
                (strategy, requested, who, decision_id),
            )
    return {**d, "decision_id": decision_id, "n_trials": req["n_trials"], "observations": len(req["returns"])}


def demote_by_breaker(conn, strategy: str, request: dict, decision: dict, who: str = "breaker") -> dict:
    """Move a strategy to shadow on a strategy-breaker trip; stored like a promotion.

    The row's request carries `breaker` (the returns and parameters), so replay
    re-runs the breaker instead of the promotion rule.
    """
    q = _quant()
    current = current_status(conn, strategy)
    req = {"strategy": strategy, "current": current, "requested": "shadow", "breaker": request}
    d = {"approved": True, "reason": f"strategy breaker: {decision['reason']}", "breaker": decision}
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO strategy_promotions (strategy, current_status, requested, approved, reason, request,
                                                decision, engine_version, requested_by)
               VALUES (%s, %s, 'shadow', TRUE, %s, %s, %s, %s, %s) RETURNING id""",
            (strategy, current, d["reason"], json.dumps(req), json.dumps(d), q.engine_version(), who),
        )
        decision_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO strategy_status (strategy, status, changed_by, decision_id) VALUES (%s, 'shadow', %s, %s)
               ON CONFLICT (strategy) DO UPDATE SET status = 'shadow', changed_by = EXCLUDED.changed_by,
                   changed_at = NOW(), decision_id = EXCLUDED.decision_id""",
            (strategy, who, decision_id),
        )
    return {**d, "decision_id": decision_id}


def replay(conn, decision_id: int) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT request, decision FROM strategy_promotions WHERE id = %s", (decision_id,))
        row = cur.fetchone()
    if row is None:
        raise KeyError(decision_id)
    if "breaker" in row[0]:  # a demotion by the strategy breaker
        b = row[0]["breaker"]
        again_b = _plans().decide(b) if "stop_at" in b else _monitor().decide(b)
        return {"decision_id": decision_id, "identical": again_b == row[1]["breaker"],
                "recorded": row[1], "replayed": again_b}
    again = decide(row[0])
    return {"decision_id": decision_id, "identical": again == row[1], "recorded": row[1], "replayed": again}


def _brief(conn, source: str) -> dict:
    """The loss plan in a few fields, and how near the strategy is to it."""
    st = _plans().state(conn, source)
    p = st["plan"]
    return {"fall": st["fall"], "size": st["size"], "says": st["says"], "since": st["since"], "bets": st["bets"],
            **({k: p[k] for k in ("halve_at", "stop_at", "at", "reason", "made_by", "run_id")} if p else {"halve_at": None, "stop_at": None})}


def summary(conn) -> list:
    """Every scored source with status, skill, track record and its deflated Sharpe."""
    q = _quant()
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source FROM signal_outcomes ORDER BY source")
        sources = [r[0] for r in cur.fetchall()]
    statuses = store.statuses(conn)
    trials = n_trials(conn)
    evidence = store.evidence(conn, sources, "*", clock.utc())
    out = []
    for s in sources:
        r = store.track_record(conn, s)
        ev = evidence[s]["all"]
        sk = {**q.alpha.skill_weight(ev["estimate"], ev["n_eff"], 0.0, config.PRIOR_N, config.MIN_SKILL_PROB),
              "n_obs": ev["n_obs"]}
        sh = q.alpha.sharpe(r, n_trials=trials) if len(r) >= 3 else {"stats": None}
        out.append({
            "strategy": s,
            "status": statuses.get(s, config.DEFAULT_STATUS) if s != "ensemble" else "n/a",
            "observations": len(r),
            "skill": sk,
            "sharpe": (sh.get("stats") or {}).get("sharpe"),
            "psr": sh.get("psr"),
            "dsr": sh.get("dsr"),
            "min_track_record": sh.get("min_track_record"),
            "n_trials": trials,
            "record": q.alpha.record(r, 252 / config.HORIZON_DAYS) if r else None,
            "sells_options": s in config.OPTION_SELLERS,
            "plan": _brief(conn, s) if s != "ensemble" else None,
        })
    return out


# ── models ───────────────────────────────────────────────────────────────────
MODEL = "model:"        # a source whose forecasts come from a fitted model has a name that begins so


def admit(conn, source: str, request: Dict[str, Any], ladder: Optional[Dict[str, Any]] = None, weights: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Judge a model on ordered folds against equal weights and linear regression, and keep the card (plan QMR4). An admitted model
    may record forecasts and starts without weight, like any source. A request that cannot be judged raises and admits nothing.
    `ladder`: steps from the simplest way up to this model (plan GDR6); one that was not won refuses the model whatever the card says.
    `weights` with their fingerprint are kept beside it, and the evidence is then kept as its folds and sums only."""
    if not source.startswith(MODEL):
        raise ValueError(f"the name of a model begins with {MODEL}")
    card = _quant().alpha.model_card(request)
    kept: Dict[str, Any] = request
    if ladder is not None:
        lost = [f"{s['of']} over {s['over']}: lower loss by {s['gain']:+.4f}, one standard error is {s['error']:.4f}" for s in ladder["steps"] if not s["passed"]]
        card = {**card, "admitted": bool(card["admitted"] and ladder["passed"] and not lost), "why": [*card["why"], *lost]}
        kept = {"ladder": ladder, **(weights or {}), "rows": len(request["outcome"]), "folds": [{k: f[k] for k in ("train", "test")} for f in request["folds"]]}
    with conn.cursor() as cur:
        cur.execute("INSERT INTO model_cards (source, at, request, card, admitted, engine) VALUES (%s, %s, %s, %s, %s, %s)",
                    (source, clock.utc(), json.dumps(kept), json.dumps(card), card["admitted"], _quant().engine_version()))
    return card


def may_record(conn, sources: Iterable[str]) -> set:
    """The sources that may record forecasts: every one that is no model, and the models whose last card admits them."""
    names = set(sources)
    models = [s for s in names if s.startswith(MODEL)]
    if not models:
        return names
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ON (source) source, admitted FROM model_cards WHERE source = ANY(%s) ORDER BY source, id DESC", (models,))
        good = {s for s, ok in cur.fetchall() if ok}
    return {s for s in names if not s.startswith(MODEL) or s in good}
