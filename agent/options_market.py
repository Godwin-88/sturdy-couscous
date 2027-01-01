"""
Options Market Data Provider — GraphAlpha perception layer (T1/T8).

Full options capability for the Alpaca paper-trading UI:
  * get_contracts / get_expirations / get_strikes  — chain discovery (any underlying)
  * get_chain                                    — contracts merged with live snapshots
  * get_snapshot                                 — bid/ask/last, implied vol, greeks, OI
  * get_bars                                     — historical OHLCV for backtesting

No hard-coded restriction on underlyings/strikes/expirations — the user can
browse and trade any Alpaca-listed US equity option from the UI. Caching + a
degrade-to-empty rule mirror agent/alpaca_data.py (never raises into the loop).
"""
from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from common.connectors import alpaca_keys
from loguru import logger

try:
    from alpaca.trading.client import TradingClient
    from alpaca.trading.requests import GetOptionContractsRequest
    from alpaca.trading.enums import ContractType
    from alpaca.data.historical import OptionHistoricalDataClient
    from alpaca.data.requests import OptionSnapshotRequest, OptionBarsRequest, OptionChainRequest
    from alpaca.data.timeframe import TimeFrame
    _ALPACA_AVAILABLE = True
except ImportError:  # pragma: no cover
    _ALPACA_AVAILABLE = False

try:
    from option_utils import build_contract_symbol, parse_contract_symbol  # noqa: E402
except ImportError:  # pragma: no cover - api container mounts agent/ as a package
    from agent.option_utils import build_contract_symbol, parse_contract_symbol  # type: ignore  # noqa: E402

CONTRACT_CACHE_TTL = float(os.getenv("ALPACA_DATA_CACHE_TTL", 240))
QUOTE_CACHE_TTL = 20.0        # seconds: quotes are asked again, the list of contracts is not
PAGE = 10_000                 # Alpaca's largest page of contracts
LAST_EXPIRY_DAYS = 1200       # the longest options run about three years


class OptionsDataProvider:
    def __init__(self):
        self.key_id = self.secret_key = ""
        self._trading_client = None
        self._data_client = None
        self._cache: dict = {}
        self._refresh()

    def _refresh(self) -> None:
        alpaca_keys.refresh(self, "_trading_client", "_data_client")

    def is_configured(self) -> bool:
        self._refresh()
        if self.key_id.startswith("your_") or self.secret_key.startswith("your_") or not _ALPACA_AVAILABLE:
            return False
        return bool(self.key_id and self.secret_key)

    @property
    def trading_client(self):
        if self.is_configured() and self._trading_client is None:
            self._trading_client = alpaca_keys.bounded(TradingClient(
                api_key=self.key_id,
                secret_key=self.secret_key,
                paper=True,
            ))
        return self._trading_client

    @property
    def data_client(self):
        if self.is_configured() and self._data_client is None:
            self._data_client = alpaca_keys.bounded(OptionHistoricalDataClient(
                api_key=self.key_id,
                secret_key=self.secret_key,
            ))
        return self._data_client

    def _cache_get(self, key):
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < (QUOTE_CACHE_TTL if key[0] in ("chain", "snapshot") else CONTRACT_CACHE_TTL):
            return hit[1]
        return None

    def _cache_set(self, key, value):
        self._cache[key] = (time.time(), value)

    def get_contracts(self, underlying: str, expiration: str | None = None,
                      contract_type: str | None = None,
                      strike_gte: float | None = None, strike_lte: float | None = None,
                      limit: int = 1000) -> list[dict]:
        """List tradable option contracts for an underlying (Alpaca contract master)."""
        k = ("contracts", underlying.upper(), expiration, contract_type, strike_gte, strike_lte, limit)
        cached = self._cache_get(k)
        if cached is not None:
            return cached
        if not self.is_configured() or self.trading_client is None:
            return []

        t = None
        if contract_type:
            tl = str(contract_type).lower()
            if tl.startswith("c"):
                t = ContractType.CALL
            elif tl.startswith("p"):
                t = ContractType.PUT
        req = GetOptionContractsRequest(
            underlying_symbols=[underlying.upper()],
            status="active",
            expiration_date=expiration,
            # Without a last day Alpaca lists only what expires by the coming weekend.
            expiration_date_gte=None if expiration else date.today(),
            expiration_date_lte=None if expiration else date.today() + timedelta(days=LAST_EXPIRY_DAYS),
            type=t,
            strike_price_gte=str(strike_gte) if strike_gte is not None else None,
            strike_price_lte=str(strike_lte) if strike_lte is not None else None,
            limit=min(limit, PAGE),
        )
        try:
            rows: list[dict] = []
            while True:
                resp = self.trading_client.get_option_contracts(req)
                rows += [c.model_dump() for c in getattr(resp, "option_contracts", None) or []]
                req.page_token = getattr(resp, "next_page_token", None)
                if not req.page_token or len(rows) >= limit:
                    break
            self._cache_set(k, rows)
            return rows
        except Exception as e:
            logger.warning(f"get_option_contracts failed for {underlying}: {e}")
            return []

    def get_expirations(self, underlying: str) -> list[str]:
        """Distinct available option expirations for an underlying (ISO dates, sorted)."""
        contracts: list[dict] = []
        if spot := self._spot(underlying):       # every expiry has strikes near the price; all strikes would be over 10,000 contracts
            for width in (0.03, 0.15):
                contracts = self.get_contracts(underlying, strike_gte=round(spot * (1 - width), 2), strike_lte=round(spot * (1 + width), 2), limit=3 * PAGE)
                if len(contracts) >= 6:
                    break
        contracts = contracts or self.get_contracts(underlying, limit=5 * PAGE)
        return sorted({str(c.get("expiration_date")) for c in contracts if c.get("expiration_date")})

    def get_strikes(self, underlying, expiration=None, contract_type=None):
        contracts = self.get_contracts(underlying, expiration=expiration,
                                       contract_type=contract_type, limit=2000)
        return sorted({float(c["strike_price"]) for c in contracts
                       if c.get("strike_price") is not None})

    @staticmethod
    def _spot(underlying: str) -> float | None:
        try:
            from trading import quotes
        except ImportError:
            from agent.trading import quotes
        try:
            q = quotes.alpaca_quotes({underlying.upper(): "equity"}).get(underlying.upper())
        except Exception as e:
            logger.debug(f"no price for {underlying}: {type(e).__name__}")
            return None
        return (q.bid + q.ask) / 2 if q and q.bid > 0 and q.ask > 0 else None

    # ── Quotes, priced by our own engine ───────────────────────────────────────
    def get_snapshot(self, contract_symbol: str) -> dict:
        """One contract: bid, ask, last, and volatility and Greeks from our engine, or `problem` with the reason."""
        sym = str(contract_symbol).upper()
        k = ("snapshot", sym)
        cached = self._cache_get(k)
        if cached is not None:
            return cached
        if not self.is_configured() or self.data_client is None:
            return {}
        try:
            resp = self.data_client.get_option_snapshot(OptionSnapshotRequest(symbol_or_symbols=[sym]))
            raw = resp.get(sym) if isinstance(resp, dict) else resp
            out = self._snapshot_to_dict(raw) if raw else {}
            if out:
                row = {"symbol": sym, **out}
                self._price([row])
                out = {x: v for x, v in row.items() if x != "symbol"}
            self._cache_set(k, out)
            return out
        except Exception as e:
            logger.warning(f"get_option_snapshot failed for {sym}: {e}")
            return {}

    def raw_chain(self, underlying: str, expiration: str | None = None, strike_gte: float | None = None,
                  strike_lte: float | None = None, with_snapshots: bool = True, snapshot_batch: int = 100) -> list[dict]:
        """Contracts merged with their live quotes, calls and puts, as the supplier sent them.

        Quotes are fetched in batches, never one call per contract."""
        contracts = self.get_contracts(underlying, expiration=expiration, strike_gte=strike_gte, strike_lte=strike_lte, limit=1000)
        rows = [self._contract_brief(c) for c in contracts]
        if not with_snapshots or not contracts or not self.is_configured() or self.data_client is None:
            return rows
        snaps: dict = {}
        symbols = [c.get("symbol") for c in contracts if c.get("symbol")]
        for i in range(0, len(symbols), snapshot_batch):
            resp = self.data_client.get_option_snapshot(OptionSnapshotRequest(symbol_or_symbols=symbols[i:i + snapshot_batch]))
            if isinstance(resp, dict):
                snaps.update(resp)
        for brief in rows:
            snap = self._snapshot_to_dict(snaps[brief["symbol"]]) if brief.get("symbol") in snaps else None
            if not snap:
                continue
            brief.update({k: v for k, v in snap.items() if v is not None or k not in brief})
            if snap.get("ask") and snap.get("bid") and snap["ask"] > snap["bid"]:
                brief["spread_pct"] = (snap["ask"] - snap["bid"]) / ((snap["ask"] + snap["bid"]) / 2)
        return rows

    def get_chain(self, underlying: str, expiration: str | None = None,
                  contract_type: str | None = None,
                  strike_gte: float | None = None, strike_lte: float | None = None,
                  with_snapshots: bool = True) -> list[dict]:
        """The chain with volatility and Greeks from our engine, every quote tested against the others.

        Calls and puts are always read together, because they test each other; `contract_type` only chooses
        what is returned."""
        k = ("chain", underlying.upper(), expiration, strike_gte, strike_lte, with_snapshots)
        rows = self._cache_get(k)
        if rows is None:
            try:
                rows = self.raw_chain(underlying, expiration, strike_gte, strike_lte, with_snapshots)
            except Exception as e:
                logger.warning(f"chain quotes failed for {underlying}: {e}")
                return []
            if with_snapshots:
                self._price(rows)
            self._cache_set(k, rows)
        want = {"c": "call", "p": "put"}.get(str(contract_type or "")[:1].lower())
        return [dict(r) for r in rows if want is None or str(getattr(r["contract_type"], "value", r["contract_type"])) == want]

    @staticmethod
    def _price(rows: list[dict]) -> None:
        """Our volatility, Greeks and verdict on each quote, in place."""
        try:
            from trading import pricing_context as pc, quotes
        except ImportError:  # the API loads this file as a package
            from agent.trading import pricing_context as pc, quotes
        now, by_name = time.time(), {}
        for r in rows:
            o = pc.parse(r.get("symbol"))
            if o is not None:
                by_name.setdefault(o.underlying, []).append(r)
        stocks = quotes.alpaca_quotes({u: "equity" for u in by_name})
        for und, group in by_name.items():
            s = stocks.get(und)
            found = pc.check(und, s.bid if s else 0.0, s.ask if s else 0.0,
                             [pc.Row(r["symbol"], r.get("bid") or 0.0, r.get("ask") or 0.0) for r in group], now)
            for r in group:
                f = found.get(r["symbol"]) or {}
                r.update(implied_volatility=f.get("iv"), iv_bid=f.get("iv_bid"), iv_ask=f.get("iv_ask"), greeks=f.get("greeks"),
                         problem=f.get("problem"), pricing=f.get("pricing"), spot=f.get("spot"))

    @staticmethod
    def _contract_brief(c: dict) -> dict:
        return {
            "symbol": c.get("symbol"),
            "underlying_symbol": c.get("underlying_symbol"),
            "root_symbol": c.get("root_symbol"),
            "expiration_date": c.get("expiration_date"),
            "contract_type": c.get("type"),
            "strike_price": c.get("strike_price"),
            "multiplier": c.get("size", 100),
            "style": c.get("style"),
            "tradable": c.get("tradable"),
            "status": c.get("status"),
            "open_interest": c.get("open_interest"),
        }

    @staticmethod
    def _snapshot_to_dict(raw: Any) -> dict:
        try:
            q = getattr(raw, "latest_quote", None)
            bid = float(getattr(q, "bid_price", 0)) if q else None
            ask = float(getattr(q, "ask_price", 0)) if q else None
            last = getattr(getattr(raw, "latest_trade", None), "price", None)
            vol = getattr(getattr(raw, "latest_trade", None), "size", None)
            iv = getattr(raw, "implied_volatility", None)
            oi = getattr(raw, "open_interest", None)
            ts = getattr(q, "timestamp", None)
            return {
                "bid": bid, "ask": ask, "last": float(last) if last is not None else None,
                "volume": float(vol) if vol is not None else None,
                "open_interest": float(oi) if oi is not None else None,
                "quoted_at": ts.isoformat() if hasattr(ts, "isoformat") else None,
                "supplier_iv": float(iv) if iv is not None else None,      # shown beside ours, never used
            }
        except Exception as e:
            logger.debug(f"snapshot parse failed: {e}")
            return {}

    # ── Historical bars (backtest) ─────────────────────────────────────────────
    def get_bars(self, contract_symbol: str, days: int = 90) -> pd.DataFrame:
        k = ("bars", contract_symbol.upper(), days)
        cached = self._cache_get(k)
        if cached is not None:
            return cached
        empty = pd.DataFrame()
        if not self.is_configured() or self.data_client is None:
            return empty
        start = datetime.utcnow() - timedelta(days=days + 5)
        try:
            resp = self.data_client.get_option_bars(
                OptionBarsRequest(
                    symbol_or_symbols=[contract_symbol.upper()],
                    timeframe=TimeFrame.Day,
                    start=start,
                )
            )
            df = getattr(resp, "df", None)
            if df is None or df.empty:
                return empty
            if contract_symbol.upper() in df.index.get_level_values(0):
                df = df.xs(contract_symbol.upper(), level=0)
            df = df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                                    "close": "Close", "volume": "Volume"})
            keep = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df.columns]
            if not keep:
                return empty
            df = df[keep].dropna()
            if isinstance(df.index, pd.DatetimeIndex) and df.index.tz is not None:
                df = df.tz_localize(None)
            df = df[~df.index.duplicated(keep="last")].sort_index()
            self._cache_set(k, df)
            return df
        except Exception as e:
            logger.warning(f"option bars failed for {contract_symbol}: {e}")
            return empty


options_provider = OptionsDataProvider()