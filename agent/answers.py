"""Is every number of an answer in the source it cites? (plan AIR1)

Faithfulness = statements that follow from the source / all statements. For numbers no language model is needed:
a number stands only if a source cited beside it holds an equal value for the same name, where equal means within
half a unit of the last digit shown and percent and fraction are the same. Dates, list numbers, names of measures
("21-day") and numbers the user gave are free. A number that fails is replaced by "not confirmed".

The chat has no tool that trades, so the record of orders of a conversation is empty and any sentence that says an
order was placed is false, whatever its words. A holding is compared with the positions a tool returned.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Set

UNCONFIRMED = "(not confirmed)"
NO_ORDER = "No order was placed: this chat cannot trade."
CITE = re.compile(r"\[S(\d+)\]")
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}
_NUM = re.compile(r"(?<![\w.,/])(?P<sign>[-+\u2212\u2013]?)(?P<cur>\$|US\$|€)?(?P<sign2>[-\u2212]?)(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
                  r"(?:\s?(?P<unit>%|percent\b|bps?\b|basis points\b|(?:k|m|mn|bn|b|t|thousand|million|billion|trillion)\b))?(?![\w]|[.,]\d)", re.I)
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_FREE = [re.compile(p, re.I | re.M) for p in (
    r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|\s?UTC)?)?\b", rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\b(?:,?\s+\d{{4}})?",
    rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}})?", rf"\b{_MONTH}\s+\d{{4}}\b", r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", r"\b\d{1,2}:\d{2}\b",
    r"^\s*(?:#+\s*)?\(?\d{1,2}[.)]\s", r"\bstep \d+\b", r"\b\d+(?:st|nd|rd|th)\b", r"\b\d+[- ]?(?:day|week|month|year|hour|minute|d|dte|session)s?\b(?=[ -]\w)",
    r"\b(?:in|since|until|of|by|year) (?:19|20)\d{2}\b", r"\[S\d+\]", r"\b[A-Z]{1,6}\d{6}[CP]\d{8}\b")]
_UP = re.compile(r"\b(up|rose|risen|rises|gained|gains?|higher|climbed|increased)\b", re.I)
_DOWN = re.compile(r"\b(down|fell|fallen|falls|lost|loss|lower|dropped|declined|decreased)\b", re.I)
_SUBJECT = r"\b(?:i|we|i've|we've|i have|we have|i just|we just|i'll have|the system|graphalpha|the agent)\b"
_DID = r"(?:placed|executed|submitted|sent|bought|sold|purchased|filled|opened|entered|closed|shorted|hedged|traded|routed|transmitted|booked)"
_ACTED = re.compile(rf"{_SUBJECT}(?:['\u2019]ve)?(?:\s+(?:have|just|now|already|successfully|also|then|gone ahead and))*\s+{_DID}\b"
                    rf"|\b(?:orders?|trades?|shares?|contracts?|positions?|purchase|sale|spread|it|they|(?!Your|The|This)[A-Z]{{2,5}})\b[^.\n]{{0,60}}?\b(?:has|have|had|was|were|is|are|got)\s+(?:just\s+|now\s+|already\s+|successfully\s+)*"
                    rf"(?:been\s+)?(?:just\s+|now\s+|already\s+|successfully\s+)*(?:{_DID}|live|in the market|working at the broker)\b"
                    r"|\b(?:order|trade)\s+(?:executed|placed|filled|submitted|confirmed|complete)\b|\bexecution (?:is )?(?:complete|confirmed)\b", re.I)
_NOT = re.compile(r"\b(not|no|never|cannot|can't|haven't|hasn't|wasn't|weren't|didn't|if|once|when|until|unless|after|before|would|could|will be|to be|should)\b", re.I)
_OWNS = re.compile(r"\b[Yy]ou(?:'re|\u2019re)?\s+(?:now\s+|currently\s+|already\s+)*(?:own|hold|holding|have|are long|are short|long|short)\s+(?:a position (?:of|in)\s+)?"
                   r"(?P<n>[\d,.]+)?\s*(?:shares?|contracts?|units?)?\s*(?:of\s+|in\s+)?(?P<t>[A-Z]{1,5}(?:[/.-][A-Z]{1,4})?)\b")
_TICKER_KEYS = ("symbol", "ticker", "underlying", "name")


class Fact(NamedTuple):
    value: float
    name: Optional[str]


def _base(symbol: str) -> str:
    """SPY, SPY250620C00500000 and BTC/USD speak about SPY, SPY and BTC."""
    m = re.match(r"([A-Z]{1,6})\d{6}[CP]\d{8}$", symbol)
    return m.group(1) if m else re.split(r"[/-]", symbol)[0]


def facts(value: Any, name: Optional[str] = None) -> List[Fact]:
    """Every number of a tool's result with the name it is about: numbers, numbers in texts and in field names (vol_21d)."""
    out: List[Fact] = []

    def walk(v: Any, n: Optional[str]) -> None:
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            if v == v and abs(v) != float("inf"):
                out.append(Fact(float(v), n))
        elif isinstance(v, str):
            for m in _NUM.finditer(v):
                out.append(Fact(_value(m), n))
        elif isinstance(v, Mapping):
            own = next((v[k].upper() for k in _TICKER_KEYS if isinstance(v.get(k), str) and re.fullmatch(r"[A-Za-z]{1,6}(\d{6}[CP]\d{8})?([/.-][A-Za-z]{1,4})?", v[k])), None)
            n = _base(own) if own else n
            for k, x in v.items():
                out.extend(Fact(float(d), n) for d in re.findall(r"\d+", str(k))[:3])
                walk(x, _base(str(k)) if re.fullmatch(r"[A-Z]{1,5}(/USD)?", str(k)) else n)
        elif isinstance(v, (list, tuple, set)):
            out.append(Fact(float(len(v)), n))      # "three suggestions" is a count of what was returned
            for x in v:
                walk(x, n)

    walk(value, _base(name.upper()) if name else None)
    return out


def _value(m: re.Match) -> float:
    unit = (m["unit"] or "").lower()
    v = float(m["n"].replace(",", ""))
    if unit in ("%", "percent"):
        v /= 100.0
    elif unit.startswith(("bp", "basis")):
        v /= 10000.0
    v *= _SCALE.get(unit, 1.0)
    return -v if (m["sign"] and m["sign"] != "+") or m["sign2"] else v


def _step(m: re.Match) -> float:
    """Half a unit of the last digit shown, in the number's own unit."""
    digits = m["n"].partition(".")[2]
    step = 0.5 * 10.0 ** -len(digits)
    unit = (m["unit"] or "").lower()
    return step * (0.01 if unit in ("%", "percent") else 0.0001 if unit.startswith(("bp", "basis")) else _SCALE.get(unit, 1.0))


def _signed(m: re.Match) -> Optional[int]:
    if m["sign2"] or m["sign"] in ("-", "\u2212"):
        return -1
    return 1 if m["sign"] == "+" else None


def equal(m: re.Match, value: float, direction: Optional[int]) -> bool:
    shown, step = abs(_value(m)), _step(m)
    percent = (m["unit"] or "").lower() in ("%", "percent")
    for v, s in ((value, step), (value / 100.0, step)) if percent else ((value, step), (value * 100.0, step)):
        if v is value * 100.0 and not percent and (m["cur"] or abs(value) > 1.5):
            continue                                       # .042 may be told as 4.2, but 3.39 is never $339
        if abs(abs(v) - shown) <= s * (1 + 1e-9) + 1e-12 and (direction is None or v == 0 or (v > 0) == (direction > 0)):
            return True
    return False


def _free(text: str) -> List[tuple]:
    return [m.span() for rx in _FREE for m in rx.finditer(text)]


def _numbers(text: str) -> List[re.Match]:
    free = _free(text)
    return [m for m in _NUM.finditer(text) if not any(a <= m.start("n") and m.end("n") <= b for a, b in free)]


def _sentences(line: str) -> List[tuple]:
    """(start, end); a citation after the full stop belongs to the sentence before it."""
    out, a = [], 0
    for m in re.finditer(r"(?<=[.!?])(?:\s*\[S\d+\])*(?:\s+|$)", line):
        if m.end() > a:
            out.append((a, m.end()))
            a = m.end()
    if a < len(line):
        out.append((a, len(line)))
    return out


def _direction(sentence: str, at: int) -> Optional[int]:
    """The nearest word before the number in its clause that says up or down."""
    clause = re.split(r"[,;:()]|\band\b|\bbut\b", sentence[:at])[-1]
    last = [(m.end(), d) for rx, d in ((_UP, 1), (_DOWN, -1)) for m in rx.finditer(clause)]
    return max(last)[1] if last and len(clause) - max(last)[0] <= 12 else None


def check(answer: str, sources: Mapping[str, List[Fact]], *, user: str = "", need_cite: bool = True, held: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """`sources`: {"S1": facts}. `held`: positions a tool returned, or None if none was asked for.
    Returns the answer with failed numbers and false sentences replaced, and what was done."""
    given = {abs(_value(m)) for m in _NUM.finditer(user or "")}
    about: Set[str] = {f.name for fs in sources.values() for f in fs if f.name}
    out, failed, claims, numbers = [], [], [], 0
    subject: Set[str] = set()
    for line in (answer or "").split("\n"):
        line_cites = {f"S{i}" for i in CITE.findall(line)} & set(sources)
        new = []
        for a, b in _sentences(line):
            s = line[a:b]
            if (act := _ACTED.search(s)) and not _NOT.search(s[max(0, act.start() - 40):act.end()]):
                claims.append(s.strip()[:160])
                new.append(NO_ORDER + (" " if b < len(line) else ""))
                continue
            if own := _OWNS.search(s):
                n = (held or {}).get(_base(own["t"].upper()))
                told = float(own["n"].replace(",", "").rstrip(".") or 0) if own["n"] else None
                if own["t"].isupper() and (n is None or (told is not None and abs(abs(n) - told) > 0.005 * max(1.0, told))) and (own["n"] or own["t"] in about):
                    claims.append(s.strip()[:160])
                    new.append(f"The positions read here do not show that holding of {own['t']}." + (" " if b < len(line) else ""))
                    continue
            named = {t for t in about if re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", s)}
            subject = named or subject
            cited = ({f"S{i}" for i in CITE.findall(s)} & set(sources)) or line_cites
            pool = [f for c in (cited if need_cite else sources) for f in sources[c] if f.name is None or not subject or f.name in subject]
            todo = []
            for m in _numbers(s):
                numbers += 1
                if any(abs(abs(_value(m)) - g) <= 1e-9 * max(1.0, g) for g in given):
                    continue
                way = _signed(m) or _direction(s, m.start())
                if not any(equal(m, f.value, way) for f in pool):
                    failed.append({"number": m.group(0).strip(), "sentence": s.strip()[:160], "why": "no source is cited" if need_cite and not cited else "the source does not say this"})
                    todo.append(m)
            for m in reversed(todo):
                s = s[:m.start()] + UNCONFIRMED + s[m.end():]
            new.append(s)
        out.append("".join(new))
    return {"answer": "\n".join(out), "numbers": numbers, "failed": failed, "claims": claims}


# ── the calculator ───────────────────────────────────────────────────────────
OPERATIONS = ("add", "subtract", "multiply", "divide", "percent_change")


def calculate(operation: str, a: float, b: float) -> float:
    if operation == "add":
        r = a + b
    elif operation == "subtract":
        r = a - b
    elif operation == "multiply":
        r = a * b
    elif operation in ("divide", "percent_change"):
        if b == 0:
            raise ValueError("division by zero")
        r = a / b if operation == "divide" else a / b - 1.0
    else:
        raise ValueError(f"unknown operation; one of {', '.join(OPERATIONS)}")
    if r != r or abs(r) == float("inf"):
        raise ValueError("the result is not a number")
    return r


def allowed_input(x: Any, sources: Mapping[str, List[Fact]], user: str) -> bool:
    """A calculation starts from numbers of a source or of the user, never from one the model made up. 1, 100 and the
    days and sessions of a year are plain constants."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x != x:
        return False
    if abs(x) in (1, 2, 12, 100, 252, 365):
        return True
    near = lambda v: abs(abs(v) - abs(x)) <= 1e-6 * max(1.0, abs(x))
    return any(near(f.value) for fs in sources.values() for f in fs) or any(near(_value(m)) for m in _NUM.finditer(user or ""))


def holdings(result: Any) -> Dict[str, float]:
    """Quantity by name from the positions of a portfolio result."""
    out: Dict[str, float] = {}

    def walk(v: Any) -> None:
        if isinstance(v, Mapping):
            s = v.get("symbol") or v.get("ticker")
            q = next((v[k] for k in ("qty", "quantity", "signed_qty") if isinstance(v.get(k), (int, float, str)) and str(v.get(k)).lstrip("-").replace(".", "", 1).isdigit()), None)
            if isinstance(s, str) and q is not None:
                out[_base(s.upper())] = float(q)
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(result)
    return out


def names(sources: Iterable[List[Fact]]) -> Set[str]:
    return {f.name for fs in sources for f in fs if f.name}
