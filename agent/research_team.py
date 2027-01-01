"""Three roles that look for a rule together, and cannot trade (plan AIR6).

  researcher  the model proposes one rule in a fixed form: a formula of the engine's small language on prices, a horizon, a
              reason and the sign it expects
  critic      our own checks, which no wording can talk round: does the rule look ahead, is it a copy of a source we have, is its
              history long enough for the skill it could have, do costs eat it. Then the model's own objections, which can only refuse
  tester      the engine on past prices, each stock against its market and sector, later days left out of the proposal

Every proposal is an attempt and counts in `trial_log`, the refused ones too, so that looking often raises the bar for all. The best
that can come out is a candidate at weight 0. This file imports nothing that places an order (`tests/test_research_team.py`).

The team works only while the last examination says that it beats one researcher with the same number of calls on twenty past
questions (`evals/research_team.py`). That needs an AI model; without one there is no answer, never an invented one."""

from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

try:
    from agent.trading import formulas
    from agent.trading.db import jsonb
    from agent.trading.quant import alpha
except ModuleNotFoundError as e:
    if e.name not in ("agent", "agent.trading"):
        raise
    from trading import formulas
    from trading.db import jsonb
    from trading.quant import alpha

HORIZONS = (5, 21)
FIELDS = {"rule": str, "horizon": int, "sign": int, "reason": str}
WARM_UP, EVERY, LEAST_SESSIONS = 300, 5, 750
COPY = 0.9                       # correlation with a source we have, from which on it is the same idea
SEEN = 0.05                      # best skill (information coefficient) that a rule on prices is allowed to hope for
FORM = ('Answer with one JSON object and nothing else: {"rule": formula, "horizon": 5 or 21 (sessions), "sign": 1 if a high value means a better '
        'return than market and sector, -1 if a worse one, "reason": one sentence}. A formula may use price, high, low, volume, mean_N, deviation_N, volatility_N '
        "(N sessions), lag(name, n) for the value n sessions ago, numbers, + - * / and brackets. Nothing later than today exists.")


class NotAvailable(RuntimeError):
    """No model, or the team has not earned its place. The text says which."""


class Refused(ValueError):
    """The critic's reason."""


# ── the fixed form ───────────────────────────────────────────────────────────
def read(text: str) -> Dict[str, Any]:
    """The proposal in the model's words, held to the form."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        raw = json.loads(m[0]) if m else None
    except json.JSONDecodeError:
        raw = None
    if not isinstance(raw, dict) or any(not isinstance(raw.get(k), t) or isinstance(raw.get(k), bool) for k, t in FIELDS.items()):
        raise Refused("the proposal is not in the form")
    p = {k: raw[k] for k in FIELDS}
    if p["horizon"] not in HORIZONS or p["sign"] not in (1, -1) or len(p["rule"]) > 300 or not 3 <= len(p["reason"].strip()) <= 500:
        raise Refused("the proposal is not in the form")
    return p


# ── scores ───────────────────────────────────────────────────────────────────
def scores(rule: str, frames: Mapping[str, pd.DataFrame], at: Sequence[int], days: Sequence[date], kept: Optional[Dict[tuple, List[float]]] = None) -> np.ndarray:
    """(days asked, names): each from that name's prices up to that day and no later; NaN where it says nothing. An input looks back
    only, so it is calculated once for a name (`kept`), and the formula is handed the part up to the day."""
    out, kept = np.full((len(at), len(frames)), np.nan), {} if kept is None else kept
    asked = alpha.formula_inputs(rule)
    for j, (name, f) in enumerate(frames.items()):
        try:
            for k in asked:
                if (name, k) not in kept:
                    kept[name, k] = formulas.series(k, f)
        except formulas.NotComputable:
            continue
        rows = {d: i for i, d in enumerate(f.index)}
        for i, n in enumerate(at):
            if days[n] not in rows:
                continue
            ends = {k: rows[days[n]] + 1 - (len(f) - len(kept[name, k])) for k in asked}      # the first values of a mean are missing
            if min(ends.values(), default=1) < 1:
                continue
            try:
                out[i, j] = formulas.value({"rule": rule}, {k: kept[name, k][max(0, e - WARM_UP):e] for k, e in ends.items()})
            except formulas.NotComputable:
                pass
    return out


def looks_ahead(rule: str, bars: pd.DataFrame) -> Optional[str]:
    """Why this rule asks for something that is not in the past. The language has no word for a later day, and `scores` hands a rule
    nothing after its own day, so an attempt ends here as an unknown input, a negative lag or an unknown word."""
    try:
        for name in alpha.formula_inputs(rule):
            formulas.series(name, bars)
        formulas.value({"rule": rule}, {k: formulas.series(k, bars) for k in alpha.formula_inputs(rule)})
    except ValueError as exc:
        return str(exc)
    return None


def _ranks(x: np.ndarray) -> np.ndarray:
    """Each day's scores as ranks from -1 to 1, so that one wild value is one name and no more."""
    r = pd.DataFrame(x).rank(axis=1, pct=True).to_numpy()
    return 2 * r - 1 - np.nanmean(2 * r - 1, axis=1, keepdims=True)


# ── critic and tester ────────────────────────────────────────────────────────
def criticise(p: Mapping[str, Any], study: "Study", objections: Callable[[Mapping[str, Any]], Optional[str]] = lambda p: None) -> None:
    """Raises Refused with the first reason. Our checks come first; the model can only add a refusal."""
    if (why := looks_ahead(p["rule"], next(iter(study.frames.values())))):
        raise Refused(f"it looks ahead or asks for what is not there: {why}")
    need = ((1.645 + 0.842) / SEEN) ** 2                       # separate results that can show such a skill at 5% with power 80% (as in `proof.py`)
    if study.separate(p["horizon"]) < need or len(study.days) < LEAST_SESSIONS:
        raise Refused(f"the history is too short: {study.separate(p['horizon']):.0f} separate results, {need:.0f} are needed")
    mine = study.of(p["rule"])
    if np.isfinite(mine).mean() < 0.5 or not np.nanstd(mine) > 0:
        raise Refused("it says nothing on most days")
    for name, theirs in study.sources.items():
        ok = np.isfinite(mine) & np.isfinite(theirs)
        if ok.sum() > 100 and abs(np.corrcoef(mine[ok], theirs[ok])[0, 1]) >= COPY:
            raise Refused(f"it is a copy of {name}")
    k = max(1, p["horizon"] // EVERY)
    turn = float(np.nanmean(np.abs(mine[k:] - mine[:-k])))
    if turn * study.cost > SEEN * study.move(p["horizon"]):
        raise Refused(f"its trades cost {turn * study.cost:.2%} each time; the best it could hope for is {SEEN * study.move(p['horizon']):.2%}")
    if (why := objections(p)):
        raise Refused(f"critic: {why[:300]}")


class Study:
    """Past prices for a question: names with their bars, the return of each after the next close less market and sector, in units of its own
    volatility, and the scores of the sources that we have. Days are asked every fifth session."""

    def __init__(self, frames: Mapping[str, pd.DataFrame], days: Sequence[date], outcomes: Mapping[int, np.ndarray], sources: Mapping[str, np.ndarray], cost: float, at: Sequence[int]):
        self.frames, self.days, self.outcomes, self.sources, self.cost, self.at = dict(frames), list(days), dict(outcomes), {k: _ranks(v) for k, v in sources.items()}, cost, list(at)
        self._kept: Dict[str, np.ndarray] = {}
        self._inputs: Dict[tuple, List[float]] = {}

    def of(self, rule: str) -> np.ndarray:
        if rule not in self._kept:
            self._kept[rule] = _ranks(scores(rule, self.frames, self.at, self.days, self._inputs))
        return self._kept[rule]

    def separate(self, horizon: int) -> float:
        """Results that do not overlap in time; names of one day count as separate once market and sector are out."""
        return float(np.isfinite(self.outcomes[horizon]).sum()) * min(1.0, EVERY / horizon)

    def move(self, horizon: int) -> float:
        return 0.02 * math.sqrt(horizon)                      # a usual daily move of 2% of what is left

    def test(self, p: Mapping[str, Any]) -> Dict[str, Any]:
        """The tester: skill with its error from the engine. Nothing here is fitted."""
        x, y = self.of(p["rule"]) * p["sign"], self.outcomes[p["horizon"]]
        obs = [{"session": self.at[i], "ticker": str(j), "x": float(x[i, j]), "y": float(y[i, j]), "sigma": 1.0} for i, j in zip(*np.nonzero(np.isfinite(x) & np.isfinite(y)))]
        e = alpha.evidence(obs, self.at[-1] + p["horizon"], 1e9, p["horizon"])["information"]
        error = 1 / math.sqrt(max(e["n_eff"], 1.0))
        return {"ic": e["estimate"], "error": error, "t": e["estimate"] / error, "separate": e["n_eff"], "results": len(obs)}


# ── the record ───────────────────────────────────────────────────────────────
def keep(conn, team: str, question: str, p: Mapping[str, Any], study: Study, refused: Optional[str], result: Optional[Mapping[str, Any]]) -> None:
    """One proposal, one attempt (CR2), whatever became of it."""
    with conn.cursor() as cur:
        cur.execute("INSERT INTO research_proposals (team, question, proposal, refused, result) VALUES (%s, %s, %s, %s, %s)", (team, question[:500], jsonb(dict(p)), refused, jsonb(dict(result)) if result else None))
        cur.execute("INSERT INTO trial_log (family, params, first_day, last_day, days) VALUES ('research', %s, %s, %s, %s)", (jsonb(dict(p)), study.days[0], study.days[-1], len(study.days)))


def work(question: str, study: Study, ask: Callable[[str, str], str], connect: Callable[[], Any], calls: int = 6, team: bool = True) -> Optional[Dict[str, Any]]:
    """Look for a rule within `calls` questions to the model; the candidate with its result, or None. With `team` the critic speaks
    and its reasons go back to the researcher; a single researcher spends the same calls on proposals only. Our own checks hold for both."""
    found, said, left = None, "", calls

    def note(p: Mapping[str, Any], refused: Optional[str], result: Optional[Mapping[str, Any]]) -> None:
        with connect() as conn:                                # never open while a model is asked
            keep(conn, "team" if team else "single", question, p, study, refused, result)
    role = "You are a careful quantitative researcher. You propose one testable rule on daily stock prices. You cannot trade. "
    while left > 0:
        left -= 1
        text = ask(role + FORM, f"Question: {question}\n{said}")
        try:
            p = read(text)
        except Refused as exc:
            note({"text": (text or "")[:500]}, str(exc), None)
            said = f"The last answer was refused: {exc}."
            continue

        def objections(q: Mapping[str, Any]) -> Optional[str]:
            nonlocal left
            if not team or left <= 0:
                return None
            left -= 1
            out = (ask("You are the critic of a proposed trading rule. Look for a flaw in its reasoning: an effect that cannot pay, a reason that does not fit the rule or its sign. "
                       "Answer OK, or the flaw in one sentence.", json.dumps(q)) or "").strip()
            return None if out.upper().startswith("OK") else out or None
        why = got = None
        try:
            criticise(p, study, objections)
            got = study.test(p)
        except Refused as exc:
            why = str(exc)
        note(p, why, got)
        if got and (found is None or got["t"] > found["result"]["t"]):
            found = {"proposal": p, "result": got, "weight": 0.0}
        said = f"Already tried: {json.dumps(p)}: " + (f"refused, {why}" if why else f"skill {got['ic']:+.4f}, error {got['error']:.4f}") + ". Propose a different idea."
    return found


# ── whether the team may work ────────────────────────────────────────────────
def allowed(conn, model: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT better FROM team_tests WHERE model = %s ORDER BY id DESC LIMIT 1", (model,))
        row = cur.fetchone()
    return bool(row and row[0])


def asker() -> Callable[[str, str], str]:
    """The model of the Settings page, without tools."""
    from common.connectors import llm
    m = llm.active()
    if m is None:
        raise NotAvailable("no AI model is set up (Settings, Connections)")
    def ask(system: str, text: str) -> str:
        return llm.chat(m, [{"role": "system", "content": system}, {"role": "user", "content": text}], 600, 0.7).get("content") or ""
    ask.model = m.model                                        # type: ignore[attr-defined]
    return ask


def view(conn) -> Dict[str, Any]:
    """What the page shows: the last examination, and the newest proposals with what became of them."""
    with conn.cursor() as cur:
        cur.execute("SELECT at, model, result, better FROM team_tests ORDER BY id DESC LIMIT 1")
        t = cur.fetchone()
        cur.execute("SELECT at, team, question, proposal, refused, result FROM research_proposals ORDER BY id DESC LIMIT 50")
        rows = [{"at": r[0].isoformat(), "team": r[1], "question": r[2], "proposal": r[3], "refused": r[4], "result": r[5]} for r in cur.fetchall()]
        cur.execute("SELECT count(*), count(*) FILTER (WHERE refused IS NULL) FROM research_proposals")
        n, kept = cur.fetchone()
    return {"examined": {"at": t[0].isoformat(), "model": t[1], "result": t[2], "better": t[3]} if t else None, "proposals": rows, "count": n, "candidates": kept}



__all__ = ["HORIZONS", "NotAvailable", "Refused", "Study", "allowed", "asker", "criticise", "keep", "looks_ahead", "read", "scores", "view", "work"]
