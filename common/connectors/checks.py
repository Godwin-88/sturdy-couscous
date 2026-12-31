"""Does a connector work? One real, harmless call with the values given; nothing is changed or sent.

Returns {ok, message, account?, models?, facts?}. Messages are written for the owner, and a
secret that a service repeats in its error is removed.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
import time
import urllib.parse
from typing import Any, Dict, List, Mapping

import httpx

from . import llm, registry, venues


def _status(r: httpx.Response, who: str) -> str:
    if r.status_code in (401, 403):
        return f"{who} refused the key."
    if r.status_code == 429:
        return f"{who} says too many requests, or the account has no credit left."
    try:
        e = r.json().get("error")
        text = e.get("message") if isinstance(e, dict) else e
    except Exception:
        text = None
    return f"{who} answered with an error ({r.status_code}): {str(text or r.reason_phrase)[:200]}"


async def _models(c: registry.Connector, m: llm.Model, http: httpx.AsyncClient) -> List[str]:
    headers = {"x-api-key": m.key, "anthropic-version": "2023-06-01"} if c.llm.get("list_auth") == "anthropic" else m.headers
    r = await http.get(f"{m.url}/models", headers=headers, params={"limit": 1000} if c.id == "anthropic" else None)
    if r.status_code != 200:
        raise PermissionError(_status(r, c.name))
    d = r.json()
    rows = d if isinstance(d, list) else d.get("data") or []
    skip = ("embed", "whisper", "tts", "moderation", "image", "guard", "dall-e", "transcribe", "realtime")
    names = [str(x["id"]).removeprefix("models/") for x in rows if x.get("id") and not any(k in x["id"].lower() for k in skip)]
    return sorted(names)[:1500]


async def ai(c: registry.Connector, v: Mapping[str, str]) -> Dict[str, Any]:
    m = llm.build(c.id, v)
    names: List[str] = []
    async with httpx.AsyncClient(timeout=20.0) as http:
        try:
            names = await _models(c, m, http)
        except PermissionError as exc:
            if c.id != "custom_ai":  # a private gateway may have no list
                return {"ok": False, "message": str(exc)}
    if not m.model:
        return {"ok": False, "need": "model", "models": names,
                "message": f"{c.name} answered. Choose a model to finish." if names else "Enter a model name to finish."}
    t = time.monotonic()
    try:
        await asyncio.to_thread(llm.chat, m, [{"role": "user", "content": "Reply with the word ready."}], 20, None, None, 45.0)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (400, 404):
            return {"ok": False, "models": names, "message": f"{c.name} cannot use the model {m.model}: "
                    + _status(exc.response, c.name)}
        return {"ok": False, "models": names, "message": _status(exc.response, c.name)}
    return {"ok": True, "models": names, "message": f"{m.model} answered in {time.monotonic() - t:.1f} s."}


async def alpaca(v: Mapping[str, str]) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0) as http:
        r = await http.get(f"{v['base_url'].rstrip('/')}/v2/account",
                           headers={"APCA-API-KEY-ID": v["key_id"], "APCA-API-SECRET-KEY": v["secret_key"]})
    if r.status_code in (401, 403):
        other = "practice" if "paper" not in v["base_url"] else "real-money"
        return {"ok": False, "message": f"Alpaca refused the keys. If they belong to a {other} account, change Account."}
    if r.status_code != 200:
        return {"ok": False, "message": _status(r, "Alpaca")}
    a = r.json()
    if a.get("trading_blocked") or a.get("account_blocked"):
        return {"ok": False, "message": "Alpaca has blocked trading on this account."}
    kind = "Practice" if "paper" in v["base_url"] else "Real-money"
    return {"ok": True, "account": str(a.get("account_number")),
            "message": f"{kind} account with ${float(a.get('equity') or 0):,.0f}."}


async def practice(cid: str, v: Mapping[str, str]) -> Dict[str, Any]:
    venue = venues.VENUES[cid](v)
    name = registry.BY_ID[cid].name
    try:
        account = await venue.account()
        held = await venue.balances()
    except venues.VenueError as exc:
        return {"ok": False, "message": f"{name} refused: {exc}"}
    if cid == "tradier":
        return {"ok": True, "account": account, "message": f"Practice account found, holding {len(held)} position(s)."}
    return {"ok": True, "account": account, "message": f"Practice account with {held.get(venues.STABLE, 0):,.0f} test dollars."}


async def kraken(v: Mapping[str, str]) -> Dict[str, Any]:
    nonce = str(int(time.time() * 1000))
    path, post = "/0/private/Balance", urllib.parse.urlencode({"nonce": nonce})
    try:
        key = base64.b64decode(v["api_secret"], validate=True)
    except ValueError:
        return {"ok": False, "message": "The private key is not complete: copy it again from Kraken."}
    sig = hmac.new(key, path.encode() + hashlib.sha256((nonce + post).encode()).digest(), hashlib.sha512).digest()
    async with httpx.AsyncClient(timeout=12.0) as http:
        r = await http.post("https://api.kraken.com" + path, content=post, headers={
            "API-Key": v["api_key"], "API-Sign": base64.b64encode(sig).decode(),
            "Content-Type": "application/x-www-form-urlencoded"})
    err = r.json().get("error")
    return {"ok": False, "message": f"Kraken refused: {', '.join(err)}"} if err else {
        "ok": True, "message": "Kraken account found."}


async def ibkr(v: Mapping[str, str]) -> Dict[str, Any]:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(v["host"], int(v["port"])), 5)
        w.close()
    except (OSError, ValueError, asyncio.TimeoutError):
        return {"ok": False, "message": f"No gateway at {v['host']}:{v['port']}. Start it with ./start.sh --with ibkr."}
    return {"ok": True, "message": "The gateway is running."}


async def fred(v: Mapping[str, str]) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0) as http:
        r = await http.get("https://api.stlouisfed.org/fred/series",
                           params={"series_id": "DGS10", "api_key": v["api_key"], "file_type": "json"})
    if r.status_code == 200:
        return {"ok": True, "message": "Key accepted."}
    return {"ok": False, "message": "FRED refused the key. It is 32 small letters and digits."
            if r.status_code == 400 else _status(r, "FRED")}


async def sec_edgar(v: Mapping[str, str]) -> Dict[str, Any]:
    contact = v["contact"].strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", contact):
        return {"ok": False, "message": "That is not an e-mail address."}
    async with httpx.AsyncClient(timeout=15.0) as http:
        r = await http.get("https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": f"GraphAlpha {contact}"})
    return {"ok": True, "message": "The SEC answers."} if r.status_code == 200 else _status(r, "The SEC")


async def speechmatics(v: Mapping[str, str]) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0) as http:
        r = await http.get("https://asr.api.speechmatics.com/v2/jobs", headers={"Authorization": f"Bearer {v['api_key']}"})
    return {"ok": True, "message": "Key accepted."} if r.status_code == 200 else {
        "ok": False, "message": _status(r, "Speechmatics")}


async def embeddings(v: Mapping[str, str]) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=20.0) as http:
        r = await http.post(f"{v['base_url'].rstrip('/')}/embeddings", headers={"Authorization": f"Bearer {v['api_key']}"},
                            json={"model": v["model"], "input": "ready"})
    if r.status_code != 200:
        return {"ok": False, "message": _status(r, "The service")}
    return {"ok": True, "message": f"{v['model']} answered ({len(r.json()['data'][0]['embedding'])} numbers per text)."}


async def _rpc(http: httpx.AsyncClient, url: str) -> int:
    r = await http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []})
    r.raise_for_status()
    return int(r.json()["result"], 16)


async def chain(c: registry.Connector, v: Mapping[str, str]) -> Dict[str, Any]:
    port = {"dreamdex": ("somnia-relay", 8450), "creditgraph": ("execution-service", 8081), "web3": ("web3-relay", 8460)}[c.id]
    async with httpx.AsyncClient(timeout=12.0) as http:
        try:
            got = await _rpc(http, v["rpc_url"])
        except Exception:
            return {"ok": False, "block": True, "message": f"The network address did not answer: {v['rpc_url']}"}
        want, label = {"web3": (11155111, "Sepolia"), "dreamdex": (50312, "Somnia"), "creditgraph": (102031, "Creditcoin")}[c.id]
        if got != want:  # a wallet key must never reach a network with real money from this page
            return {"ok": False, "block": True, "message": f"This address is network {got}, not the {label} test network."}
        if v.get("ws_url"):
            try:
                live = await _rpc(http, v["ws_url"].replace("wss://", "https://").replace("ws://", "http://"))
            except Exception:
                live = None
            if live != want:
                return {"ok": False, "block": True, "message": f"The live address could not be confirmed as the {label} test network."}
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(*port), 3)
        w.close()
    except (OSError, asyncio.TimeoutError):
        return {"ok": True, "message": f"The network answers. Its helper program is not running yet: "
                f"start it with ./start.sh --with {c.service}."}
    return {"ok": True, "message": "The network answers and its helper program is running."}


def _email(v: Mapping[str, str]) -> Dict[str, Any]:
    import smtplib

    from agent.trading import alarms

    try:
        alarms.send_email(*alarms.text_of({"kind": "test", "alarm": None}), dict(v))
    except smtplib.SMTPAuthenticationError:
        return {"ok": False, "message": "The e-mail service refused the password. Use an app password, not your normal one."}
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused):
        return {"ok": False, "message": "The e-mail service refused one of the addresses."}
    return {"ok": True, "message": f"A test message is on its way to {v['to']}. Look in the spam folder if it does not arrive."}


async def email(v: Mapping[str, str]) -> Dict[str, Any]:
    if any(v[k].count("@") != 1 or any(ch.isspace() for ch in v[k]) for k in ("to", "account")):
        return {"ok": False, "message": "Enter one e-mail address in each field."}
    return await asyncio.to_thread(_email, v)


async def check(cid: str, v: Mapping[str, str]) -> Dict[str, Any]:
    c = registry.BY_ID[cid]
    missing = [f.label for f in c.fields if f.required and not v.get(f.name) and f.kind != "model"]
    if missing:
        return {"ok": False, "message": "Still missing: " + ", ".join(missing) + "."}
    try:
        if c.group == "ai":
            out = await ai(c, v)
        elif c.group == "chains":
            out = await chain(c, v)
        elif cid in venues.VENUES:
            out = await practice(cid, v)
        else:
            out = await {"alpaca": alpaca, "kraken": kraken, "ibkr": ibkr, "fred": fred, "sec_edgar": sec_edgar, "speechmatics": speechmatics,
                         "embeddings": embeddings, "email": email}[cid](v)
    except (httpx.TimeoutException, asyncio.TimeoutError):
        out = {"ok": False, "message": f"{c.name} did not answer in time."}
    except (httpx.TransportError, httpx.InvalidURL, OSError):
        out = {"ok": False, "message": f"{c.name} could not be reached. Check the address and your internet connection."}
    except Exception as exc:
        out = {"ok": False, "message": f"{c.name} gave an answer that could not be read ({type(exc).__name__})."}
    for f in c.fields:
        if f.secret and len(v.get(f.name, "")) >= 4:
            out["message"] = out["message"].replace(v[f.name], "•••")
    return out
