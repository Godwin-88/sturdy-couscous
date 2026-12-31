"""Signed calls to the practice brokers: one small client per service, used by the Settings check
and by `agent/trading/practice.py`. Only practice addresses are accepted.

Binance: HMAC-SHA256 of the query. Bybit v5: HMAC-SHA256 of time + key + window + payload.
OKX v5: base64 HMAC-SHA256 of time + method + path + body, with `x-simulated-trading: 1`.
Tradier: bearer token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Mapping, Optional

import httpx

STABLE = "USDT"  # the practice exchanges trade against it; it is counted as a dollar


class VenueError(RuntimeError):
    """The service answered and refused. `code` is its own error code."""

    def __init__(self, message: str, code: Any = None):
        super().__init__(message)
        self.code = code


def base_coin(symbol: str) -> str:
    """BTC-USD, BTC/USD or BTCUSD → BTC."""
    s = symbol.upper().replace("/", "-")
    return s[:-4] if s.endswith("-USD") else s[:-3] if s.endswith("USD") else s


def order_ref(coid: str) -> str:
    """The same order always gets the same id at the exchange: 32 letters and digits fit all of them."""
    return uuid.uuid5(uuid.NAMESPACE_URL, "graphalpha:" + coid).hex


def floor_to(qty: float, step: str) -> float:
    s = Decimal(step)
    return float(Decimal(str(qty)) // s * s) if s > 0 else qty


class Venue:
    id = ""
    hosts: tuple = ()

    def __init__(self, fields: Mapping[str, str], transport: Optional[httpx.AsyncBaseTransport] = None):
        self.f = dict(fields)
        self.host = (self.f.get("base_url") or self.hosts[0]).rstrip("/")
        if self.host not in self.hosts:
            raise VenueError(f"{self.host} is not a practice address")
        self.transport = transport

    async def _http(self, method: str, path: str, **kw) -> httpx.Response:
        async with httpx.AsyncClient(timeout=10.0, transport=self.transport) as c:
            return await c.request(method, self.host + path, **kw)

    @staticmethod
    def _json(r: httpx.Response) -> Any:
        """A refusal is only a 4xx with a body; anything else leaves the outcome unknown."""
        try:
            return r.json()
        except ValueError:
            if 400 <= r.status_code < 500:
                raise VenueError(r.text.strip()[:200] or f"HTTP {r.status_code}", r.status_code)
            raise RuntimeError(f"HTTP {r.status_code} without an answer")


class Binance(Venue):
    id, hosts = "binance_testnet", ("https://testnet.binance.vision",)

    async def call(self, method: str, path: str, signed: bool = True, **params) -> Any:
        query = str(httpx.QueryParams({**params, **({"timestamp": int(time.time() * 1000), "recvWindow": 5000} if signed else {})}))
        if signed:
            query += "&signature=" + hmac.new(self.f["secret_key"].encode(), query.encode(), hashlib.sha256).hexdigest()
        r = await self._http(method, f"{path}?{query}", headers={"X-MBX-APIKEY": self.f["api_key"]} if signed else {})
        d = self._json(r)
        if r.status_code >= 500:  # Binance: execution status unknown
            raise RuntimeError(f"HTTP {r.status_code}: {d}")
        if r.status_code >= 400:
            raise VenueError(d.get("msg", f"HTTP {r.status_code}"), d.get("code"))
        return d

    def pair(self, symbol: str) -> str:
        return base_coin(symbol) + STABLE

    async def account(self) -> str:
        d = await self.call("GET", "/api/v3/account")
        if not d.get("canTrade", True):
            raise VenueError("this key may not trade")
        return str(d.get("uid") or hashlib.sha256(self.f["api_key"].encode()).hexdigest()[:12])

    async def balances(self) -> Dict[str, float]:
        d = await self.call("GET", "/api/v3/account")
        return {b["asset"]: float(b["free"]) + float(b["locked"]) for b in d["balances"]}

    async def quote(self, symbol: str) -> Dict[str, float]:
        d = await self.call("GET", "/api/v3/ticker/bookTicker", signed=False, symbol=self.pair(symbol))
        # The book ticker carries no time: it is the state at the moment of the answer.
        return {"bid": float(d["bidPrice"]), "ask": float(d["askPrice"]), "ts": time.time()}

    async def round_qty(self, symbol: str, qty: float) -> float:
        d = await self.call("GET", "/api/v3/exchangeInfo", signed=False, symbol=self.pair(symbol))
        lots = {x["filterType"]: x for x in d["symbols"][0]["filters"]}["LOT_SIZE"]
        q = floor_to(qty, lots["stepSize"])
        return q if q >= float(lots["minQty"]) else 0.0

    async def place(self, coid: str, symbol: str, side: str, qty: float, limit: Optional[float]) -> str:
        extra = {"type": "LIMIT", "timeInForce": "GTC", "price": f"{limit:.8f}".rstrip("0").rstrip(".")} if limit else {"type": "MARKET"}
        d = await self.call("POST", "/api/v3/order", symbol=self.pair(symbol), side=side.upper(),
                            quantity=f"{qty:.8f}", newClientOrderId=order_ref(coid), **extra)
        return str(d["orderId"])

    async def lookup(self, coid: str, symbol: str) -> Optional[Dict[str, Any]]:
        try:
            d = await self.call("GET", "/api/v3/order", symbol=self.pair(symbol), origClientOrderId=order_ref(coid))
        except VenueError as exc:
            if exc.code == -2013:  # order does not exist
                return None
            raise
        qty, quote = float(d["executedQty"]), float(d["cummulativeQuoteQty"])
        fee = 0.0
        if qty > 0:
            for t in await self.call("GET", "/api/v3/myTrades", symbol=self.pair(symbol), orderId=d["orderId"]):
                c = float(t["commission"])
                fee += c if t["commissionAsset"] == STABLE else c * float(t["price"]) if t["commissionAsset"] == base_coin(symbol) else 0.0
        end = {"FILLED": "filled", "CANCELED": "cancelled", "EXPIRED": "expired", "EXPIRED_IN_MATCH": "expired",
               "REJECTED": "broker_rejected"}.get(d["status"])
        return {"id": str(d["orderId"]), "qty": qty, "price": quote / qty if qty else None, "fee": fee, "end": end}


class Bybit(Venue):
    id, hosts = "bybit_testnet", ("https://api-testnet.bybit.com", "https://api-demo.bybit.com")

    async def call(self, method: str, path: str, signed: bool = True, **params) -> Any:
        query = str(httpx.QueryParams(params)) if method == "GET" else ""
        body = json.dumps(params) if method == "POST" else ""
        headers = {"Content-Type": "application/json"}
        if signed:
            ts = str(int(time.time() * 1000))
            sig = hmac.new(self.f["secret_key"].encode(), (ts + self.f["api_key"] + "5000" + (query or body)).encode(),
                           hashlib.sha256).hexdigest()
            headers.update({"X-BAPI-API-KEY": self.f["api_key"], "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": "5000",
                            "X-BAPI-SIGN": sig})
        r = await self._http(method, path + (f"?{query}" if query else ""), content=body or None, headers=headers)
        d = self._json(r)
        if r.status_code >= 500 or d.get("retCode") in (10000, 10016):  # server error: outcome unknown
            raise RuntimeError(f"Bybit: {d.get('retMsg') or r.status_code}")
        if d.get("retCode") != 0:
            raise VenueError(d.get("retMsg") or f"error {d.get('retCode')}", d.get("retCode"))
        return {**d["result"], "_ms": d.get("time")}

    def pair(self, symbol: str) -> str:
        return base_coin(symbol) + STABLE

    async def account(self) -> str:
        d = await self.call("GET", "/v5/user/query-api")
        if d.get("readOnly") == 1:
            raise VenueError("this key is read-only: allow spot trading on it")
        return str(d.get("userID"))

    async def balances(self) -> Dict[str, float]:
        d = await self.call("GET", "/v5/account/wallet-balance", accountType="UNIFIED")
        return {c["coin"]: float(c["walletBalance"] or 0) for a in d["list"] for c in a["coin"]}

    async def quote(self, symbol: str) -> Dict[str, float]:
        d = await self.call("GET", "/v5/market/tickers", signed=False, category="spot", symbol=self.pair(symbol))
        t = d["list"][0]
        return {"bid": float(t["bid1Price"]), "ask": float(t["ask1Price"]), "ts": float(d["_ms"]) / 1000}

    async def round_qty(self, symbol: str, qty: float) -> float:
        d = await self.call("GET", "/v5/market/instruments-info", signed=False, category="spot", symbol=self.pair(symbol))
        lot = d["list"][0]["lotSizeFilter"]
        q = floor_to(qty, lot["basePrecision"])
        return q if q >= float(lot["minOrderQty"]) else 0.0

    async def place(self, coid: str, symbol: str, side: str, qty: float, limit: Optional[float]) -> str:
        extra = {"orderType": "Limit", "price": f"{limit:.8f}".rstrip("0").rstrip(".")} if limit else {"orderType": "Market", "marketUnit": "baseCoin"}
        d = await self.call("POST", "/v5/order/create", category="spot", symbol=self.pair(symbol), side=side.capitalize(),
                            qty=f"{qty:.8f}".rstrip("0").rstrip("."), orderLinkId=order_ref(coid), **extra)
        return str(d["orderId"])

    async def lookup(self, coid: str, symbol: str) -> Optional[Dict[str, Any]]:
        for path in ("/v5/order/realtime", "/v5/order/history"):
            rows = (await self.call("GET", path, category="spot", orderLinkId=order_ref(coid)))["list"]
            if rows:
                break
        else:
            return None
        d = rows[0]
        qty, price = float(d["cumExecQty"] or 0), float(d["avgPrice"] or 0)
        fee = float(d.get("cumExecFee") or 0) * (price if d["side"] == "Buy" else 1.0)  # charged in what is received
        end = {"Filled": "filled", "Cancelled": "cancelled", "PartiallyFilledCanceled": "cancelled", "Deactivated": "cancelled",
               "Rejected": "broker_rejected"}.get(d["orderStatus"])
        return {"id": str(d["orderId"]), "qty": qty, "price": price or None, "fee": fee, "end": end}


class Okx(Venue):
    id, hosts = "okx_demo", ("https://www.okx.com", "https://eea.okx.com", "https://us.okx.com")

    async def call(self, method: str, path: str, signed: bool = True, **params) -> Any:
        if method == "GET" and params:
            path += "?" + str(httpx.QueryParams(params))
        body = json.dumps(params) if method == "POST" else ""
        headers = {"Content-Type": "application/json", "x-simulated-trading": "1"}
        if signed:
            ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            sig = hmac.new(self.f["secret_key"].encode(), (ts + method + path + body).encode(), hashlib.sha256).digest()
            headers.update({"OK-ACCESS-KEY": self.f["api_key"], "OK-ACCESS-SIGN": base64.b64encode(sig).decode(),
                            "OK-ACCESS-TIMESTAMP": ts, "OK-ACCESS-PASSPHRASE": self.f["passphrase"]})
        r = await self._http(method, path, content=body or None, headers=headers)
        d = self._json(r)
        if r.status_code >= 500:
            raise RuntimeError(f"OKX: HTTP {r.status_code}")
        rows = d.get("data") or []
        if str(d.get("code")) != "0":
            first = rows[0] if rows and isinstance(rows[0], dict) else {}
            raise VenueError(first.get("sMsg") or d.get("msg") or "refused", first.get("sCode") or d.get("code"))
        return rows

    def pair(self, symbol: str) -> str:
        return f"{base_coin(symbol)}-{STABLE}"

    async def account(self) -> str:
        return str((await self.call("GET", "/api/v5/account/config"))[0]["uid"])

    async def balances(self) -> Dict[str, float]:
        rows = await self.call("GET", "/api/v5/account/balance")
        return {d["ccy"]: float(d["cashBal"] or 0) for r in rows for d in r["details"]}

    async def quote(self, symbol: str) -> Dict[str, float]:
        t = (await self.call("GET", "/api/v5/market/ticker", signed=False, instId=self.pair(symbol)))[0]
        return {"bid": float(t["bidPx"]), "ask": float(t["askPx"]), "ts": float(t["ts"]) / 1000}

    async def round_qty(self, symbol: str, qty: float) -> float:
        i = (await self.call("GET", "/api/v5/public/instruments", signed=False, instType="SPOT", instId=self.pair(symbol)))[0]
        q = floor_to(qty, i["lotSz"])
        return q if q >= float(i["minSz"]) else 0.0

    async def place(self, coid: str, symbol: str, side: str, qty: float, limit: Optional[float]) -> str:
        extra = {"ordType": "limit", "px": f"{limit:.8f}".rstrip("0").rstrip(".")} if limit else {"ordType": "market", "tgtCcy": "base_ccy"}
        d = await self.call("POST", "/api/v5/trade/order", instId=self.pair(symbol), tdMode="cash", side=side,
                            sz=f"{qty:.8f}".rstrip("0").rstrip("."), clOrdId=order_ref(coid), **extra)
        return str(d[0]["ordId"])

    async def lookup(self, coid: str, symbol: str) -> Optional[Dict[str, Any]]:
        try:
            d = (await self.call("GET", "/api/v5/trade/order", instId=self.pair(symbol), clOrdId=order_ref(coid)))[0]
        except VenueError as exc:
            if str(exc.code) == "51603":  # order does not exist
                return None
            raise
        qty, price = float(d["accFillSz"] or 0), float(d["avgPx"] or 0)
        fee = -float(d.get("fee") or 0) * (price if d.get("feeCcy") == base_coin(symbol) else 1.0)
        end = {"filled": "filled", "canceled": "cancelled", "mmp_canceled": "cancelled"}.get(d["state"])
        return {"id": str(d["ordId"]), "qty": qty, "price": price or None, "fee": fee, "end": end}


class Tradier(Venue):
    id, hosts = "tradier", ("https://sandbox.tradier.com",)

    async def call(self, method: str, path: str, **params) -> Any:
        kw = {"params": params} if method == "GET" else {"data": params}
        r = await self._http(method, "/v1" + path, headers={"Authorization": f"Bearer {self.f['api_key']}",
                                                            "Accept": "application/json"}, **kw)
        if r.status_code == 401:
            raise VenueError("the access token was refused", 401)
        d = self._json(r)
        if r.status_code >= 500:
            raise RuntimeError(f"Tradier: HTTP {r.status_code}")
        errors = (d.get("errors") or d.get("fault") or {}) if isinstance(d, dict) else {}
        if r.status_code >= 400 or errors:
            e = errors.get("error") or errors.get("faultstring") or f"HTTP {r.status_code}"
            raise VenueError("; ".join(e) if isinstance(e, list) else str(e), r.status_code)
        return d

    @staticmethod
    def _list(node: Any, key: str) -> list:
        """Tradier sends "null" for none and a bare object for one."""
        got = node.get(key) if isinstance(node, dict) else None
        return got if isinstance(got, list) else [got] if got else []

    async def account(self) -> str:
        d = await self.call("GET", "/user/profile")
        accounts = self._list(d["profile"], "account")
        if not accounts:
            raise VenueError("this token has no account")
        return str(accounts[0]["account_number"])

    async def balances(self) -> Dict[str, float]:
        d = await self.call("GET", f"/accounts/{await self.account()}/positions")
        return {p["symbol"]: float(p["quantity"]) for p in self._list(d.get("positions"), "position")}

    async def round_qty(self, symbol: str, qty: float) -> float:
        return float(math.floor(qty + 1e-9))  # whole shares only

    async def place(self, coid: str, symbol: str, side: str, qty: float, limit: Optional[float]) -> str:
        held = (await self.balances()).get(symbol, 0.0)
        if side == "sell" and 0 < held < qty or side == "buy" and held < 0 and qty > -held:
            raise VenueError(f"{side} {qty:g} crosses zero (held {held:g}): send it as two orders")
        action = ("sell" if held > 0 else "sell_short") if side == "sell" else ("buy_to_cover" if held < 0 else "buy")
        d = await self.call("POST", f"/accounts/{await self.account()}/orders", **{"class": "equity"}, symbol=symbol.replace(".", "/"),
                            side=action, quantity=str(int(qty)), duration="day", type="limit" if limit else "market",
                            tag=order_ref(coid), **({"price": f"{limit:.2f}"} if limit else {}))
        return str(d["order"]["id"])

    async def lookup(self, coid: str, symbol: str) -> Optional[Dict[str, Any]]:
        d = await self.call("GET", f"/accounts/{await self.account()}/orders", includeTags="true")
        hit = [o for o in self._list(d.get("orders"), "order") if o.get("tag") == order_ref(coid)]
        if not hit:
            return None
        o = hit[0]
        qty = float(o.get("exec_quantity") or 0)
        end = {"filled": "filled", "canceled": "cancelled", "expired": "expired", "rejected": "broker_rejected",
               "error": "broker_rejected"}.get(o["status"])
        return {"id": str(o["id"]), "qty": qty, "price": float(o.get("avg_fill_price") or 0) or None, "fee": 0.0, "end": end}


VENUES = {v.id: v for v in (Tradier, Binance, Bybit, Okx)}
