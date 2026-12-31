"""Which names of the asset register a text is about (plan AIR4, TUR3).

A word counts only when it can hardly mean anything else: `$ABC`, "(ABC)" or "NASDAQ: ABC", a company's name, or
capitals next to a trading word. "On", "a" and "all" are tickers too, so a bare word is never one.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Dict, Iterable, List, Set

from . import prices, register
from .db import connect

NAMED, KEPT_S = 1500, 3600
_FORM = re.compile(r"[,.]?\s+(incorporated|inc|corporation|corp|company|co|plc|ltd|limited|holdings?|group|n\.?v|s\.?a|ag|se|lp|trust|class [abc]|common stock|ordinary shares?|"
                   r"american depositary shares?|\(the\)|the)\.?$", re.I)
# Company names that are also ordinary words; they need their symbol.
_WORDS = {"target", "gap", "block", "unity", "snap", "match", "ball", "best", "chart", "clear", "first", "general", "global", "key", "match group", "national",
          "news", "nu", "on", "open", "progressive", "root", "service", "southern", "square", "sun", "trade desk", "travelers", "visa", "williams", "energy",
          "gold", "silver", "oil", "bank", "market", "the", "american", "united", "health", "power", "water", "opendoor", "affirm", "celsius", "coherent", "hims", "peloton"}
_WORDS -= {"visa", "opendoor", "peloton", "travelers"}
_CASHTAG = re.compile(r"\$([A-Za-z]{1,5}(?:[./-][A-Za-z]{1,3})?)(?![\w])")
_LISTED = re.compile(r"\((?:[A-Za-z ]{2,12}:\s*)?([A-Z]{1,5}(?:\.[A-Z])?)\)|\b(?:NASDAQ|NYSE|AMEX|ARCA|CBOE)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\b")
_TRADE = (r"(?:buy|sell|short|long|hedge|trade|order|own|hold|position|shares?|stock|calls?|puts?|options?|spread|chain|draft|propose|prefill|of|on|in|for|"
          r"about|is|vs|and|or|how|with|price)")
_BESIDE = re.compile(rf"(?i:\b{_TRADE})\s+(?:(?i:an?|the|some|my|\d+(?:\s+shares?\s+of)?)\s+)?([A-Z]{{2,5}}(?:[./-][A-Z]{{1,3}})?)\b|"
                     rf"\b([A-Z]{{2,5}}(?:[./-][A-Z]{{1,3}})?)(?:'s)?\s+(?i:{_TRADE})\b")
_kept: Dict[str, tuple] = {}
_lock = threading.Lock()


def known(symbols: Iterable[str]) -> Set[str]:
    """Those the register has, in its spelling. Without the database: the starter list."""
    asked = {prices.canonical(f"{s}/USD" if f"{s}/USD" in register.STARTER else s) for s in symbols}   # BTC is the coin, not the trust
    if not asked:
        return set()
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT symbol FROM assets WHERE symbol = ANY(%s)", (list(asked),))
            return {r[0] for r in cur.fetchall()} | (asked & set(register.STARTER))
    except Exception:
        return asked & set(register.STARTER)


def _short(name: str) -> str:
    old = None
    while old != name:
        old, name = name, _FORM.sub("", name.strip())
    return name


def by_name() -> Dict[str, str]:
    """Company and coin names to symbols: the names that trade the most, and every coin of the starter list."""
    with _lock:
        t, v = _kept.get("names", (float("-inf"), {}))
        if time.monotonic() - t < KEPT_S and v:
            return v
        rows: List[tuple] = [(s, r[0]) for s, r in register.STARTER.items()]
        try:
            with connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT symbol, name FROM assets WHERE class IN ('stock', 'crypto') AND (tradable IS NOT FALSE) "
                            "ORDER BY dollar_volume DESC NULLS LAST, symbol LIMIT %s", (NAMED,))
                rows += cur.fetchall()
        except Exception:
            pass
        out: Dict[str, str] = {}
        for symbol, name in rows:
            short = _short(name or "")
            if len(short) >= 3 and short.lower() not in _WORDS and short.upper() != symbol:
                out.setdefault(short, symbol)
        _kept["names"] = (time.monotonic(), out)
        return out


def company(text: str) -> Set[str]:
    words = by_name()
    # Written as a name: with its capital letter, as a whole word.
    return {s for n, s in words.items() if n in text and re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text)}


def in_text(text: str) -> Set[str]:
    """Names a headline is about: cashtags, listings in brackets and company names."""
    got = {m.group(1).upper() for m in _CASHTAG.finditer(text)} | {a or b for a, b in _LISTED.findall(text)}
    return known(got) | company(text)


def by_user(text: str) -> Set[str]:
    """Names the user asked about: also capitals next to a trading word, and a message that is only a symbol."""
    got = {m.group(1).upper() for m in _CASHTAG.finditer(text)} | {a or b for a, b in _LISTED.findall(text)}
    if not text.isupper():          # in a message written all in capitals every word would look like a ticker
        for a, b in _BESIDE.findall(text):
            got.add(a or b)
    if re.fullmatch(r"\s*[A-Za-z]{1,5}([./-][A-Za-z]{1,3})?\s*[?!.]?\s*", text):
        got.add(text.strip(" ?!.\n\t").upper())
    return known(got) | company(text)
