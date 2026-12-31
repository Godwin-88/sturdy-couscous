"""What a symbol is, read from the symbol itself and never from the caller (plan AR1).

Only US stocks and funds, listed US options, crypto against the dollar and event
contracts can be priced and margined here. A futures price taken for a share price, or
yen for dollars, gives a wrong size, so everything else is refused with its reason.
A symbol of the right form that does not exist is refused by the gate: it has no history.
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

_OPTION = re.compile(r"[A-Z]{1,6}\d{6}[CP]\d{8}")
_CRYPTO = re.compile(r"[A-Z0-9]{2,10}[-/](USD[TC]?|[A-Z]{3})")
_CRYPTO_JOINED = re.compile(r"(BTC|XBT|ETH|SOL|AVAX|DOGE|LTC|BCH|LINK|UNI|AAVE|DOT|XRP|ADA|MATIC|SHIB)USD")
_STOCK = re.compile(r"[A-Z]{1,5}")
_SHARE_CLASS = re.compile(r"[A-Z]{1,5}[.\-/][ABC]")


def classify(symbol: str) -> Tuple[Optional[str], Optional[str]]:
    """(asset class, None), or (None, why it cannot be handled)."""
    s = str(symbol or "").strip().upper()
    if re.fullmatch(r"EC:[0-9A-F]{12}:[UD]", s):
        return "event", None
    if s.endswith("=F"):
        return None, f"{s} is a future: not supported"
    if s.endswith("=X"):
        return None, f"{s} is a currency pair: not supported"
    if s.startswith("^"):
        return None, f"{s} is an index: it cannot be traded"
    if _OPTION.fullmatch(s):
        return "option", None
    if _SHARE_CLASS.fullmatch(s):
        return "equity", None
    if _CRYPTO_JOINED.fullmatch(s):
        return "crypto", None
    if _CRYPTO.fullmatch(s):
        return ("crypto", None) if s.endswith("USD") else (None, f"{s} is not quoted in US dollars")
    if "." in s:
        return None, f"{s} is listed outside the US or not in dollars: not supported"
    if _STOCK.fullmatch(s):
        return "equity", None
    return None, f"{s or 'empty symbol'} is not a known US stock, fund, option, crypto pair or event contract"


def resolve(symbol: str, claimed: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """The symbol's own class; refused if the caller meant contracts and it is not one, or the reverse."""
    actual, why = classify(symbol)
    if actual and claimed and actual != claimed and {"option", "event"} & {actual, claimed}:
        return None, f"{symbol} is {actual}, but the order says {claimed}"
    return actual, why
