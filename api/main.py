"""
GraphAlpha FastAPI Gateway
WebSocket endpoint broadcasts live agent events from Redis pub/sub.
"""

import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger
from prometheus_client import make_asgi_app

from routes.agent     import router as agent_router
from routes.signals   import router as signals_router
from routes.positions import router as positions_router
from routes.graph     import router as graph_router
from routes.backtest  import evenings, router as backtest_router
from routes.market        import router as market_router
from routes.intelligence  import router as intelligence_router
from routes.research      import router as research_router
from routes.analytics     import router as analytics_router
from routes.alpaca        import router as alpaca_router
from routes.options       import router as options_router
from routes.chat          import router as chat_router
from routes.crypto         import router as crypto_router
from routes.settings       import router as settings_router
from routes.dreamdex       import router as dreamdex_router
from routes.defi           import router as defi_router
from routes.creditgraph    import router as creditgraph_ui_router
from routes.fund           import router as fund_router
from routes.trading        import router as trading_router
from routes.charts         import router as charts_router
from routes.operate        import router as operate_router
from routes.assets         import router as assets_router
from routes.portfolio      import router as portfolio_router
from routes.ideas          import router as ideas_router
from agent                 import theory
from agent.trading         import alarms
from common                import events

# ── CreditGraph (P10): Attestcoin × Creditcoin risk surface, mounted at /api/v1 ──
try:
    from creditgraph.api.v1.router import api_router as creditgraph_api_router
    from creditgraph.db.neo4j import close_neo4j as creditgraph_close_neo4j
    from creditgraph.db.neo4j import init_neo4j as creditgraph_init_neo4j
    from creditgraph.db.redis_client import close_redis as creditgraph_close_redis
    from creditgraph.db.redis_client import init_redis as creditgraph_init_redis
    _CREDITGRAPH_AVAILABLE = True
except Exception:  # pragma: no cover - import-time guard keeps gateway booting
    _CREDITGRAPH_AVAILABLE = False

load_dotenv()
os.environ.setdefault("SERVICE_NAME", "api")

REDIS_URL = (
    f"redis://{os.getenv('REDIS_HOST', 'redis')}:"
    f"{os.getenv('REDIS_PORT', 6379)}"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("GraphAlpha API starting")
    # The watcher runs here and not in the agent, so that a stopped agent is noticed.
    stop = threading.Event()
    if os.getenv("ALARMS", "on") == "on":
        threading.Thread(target=alarms.run_forever, args=(stop,), name="alarms", daemon=True).start()
        threading.Thread(target=evenings, args=(stop,), name="evenings", daemon=True).start()
        theory.start()
    if _CREDITGRAPH_AVAILABLE:
        try:
            await creditgraph_init_neo4j()
            await creditgraph_init_redis()
            logger.info("CreditGraph dependencies connected")
        except Exception as e:
            logger.warning(f"CreditGraph init skipped (non-fatal): {e}")
    yield
    stop.set()
    if _CREDITGRAPH_AVAILABLE:
        try:
            await creditgraph_close_redis()
            await creditgraph_close_neo4j()
        except Exception as e:
            logger.warning(f"CreditGraph close skipped (non-fatal): {e}")
    logger.info("GraphAlpha API shutting down")


app = FastAPI(
    title="GraphAlpha",
    description="Knowledge Graph-Grounded Autonomous Trading Agent",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



class RequestEvents:
    """One event for each request that changes something, fails or takes over a second (plan OER2). The many quick
    reads of the open screens are left out: they would bury the rest. Every answer names its trace."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(("/metrics", "/health")):
            return await self.app(scope, receive, send)
        status = 500

        async def answer(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message["headers"], (b"x-trace-id", ev.trace_id.encode())]}
            await send(message)

        with events.trace():
            ev = events.Span("request", {"method": scope["method"]})
            token = events.enter(ev)
            try:
                await self.app(scope, receive, answer)
            finally:
                ms = events.leave(ev, token)
                if scope["method"] not in ("GET", "HEAD", "OPTIONS") or status >= 400 or ms > 1000:
                    route = scope.get("route")
                    ev.set(route=getattr(route, "path", None) or "unknown address", status=status)
                    if status >= 500:
                        ev.failed(f"HTTP {status}")
                    elif status >= 400:
                        ev.refused(f"HTTP {status}")
                    events.record(ev)


app.add_middleware(RequestEvents)

# Prometheus metrics sub-app
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)

app.include_router(trading_router)
app.include_router(charts_router)
app.include_router(operate_router)
app.include_router(assets_router)
app.include_router(portfolio_router)
app.include_router(ideas_router)
app.include_router(agent_router)
app.include_router(signals_router)
app.include_router(positions_router)
app.include_router(graph_router)
app.include_router(backtest_router)
app.include_router(market_router)
app.include_router(intelligence_router)
app.include_router(research_router)
app.include_router(analytics_router)
app.include_router(alpaca_router)
app.include_router(options_router)
app.include_router(chat_router)
app.include_router(crypto_router)
app.include_router(settings_router)
app.include_router(dreamdex_router)
app.include_router(defi_router)
app.include_router(creditgraph_ui_router)
app.include_router(fund_router)

if _CREDITGRAPH_AVAILABLE:
    app.include_router(creditgraph_api_router, prefix="/api/v1")


# ── Global exception handler: ensures CORS headers on all error responses ─────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception on {request.method} {request.url.path}: {exc}")
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {exc}"},
    )


@app.get("/health")
@app.get("/health/live")
def live():
    """This process answers. Whether the platform works is `/health/ready`."""
    return {"status": "ok", "version": "1.0.0"}


@app.get("/health/ready")
def ready():
    """Every part with its age; 503 when one is known to be down. For people and alarms: it restarts nothing."""
    from agent.trading import health

    parts = health.parts()
    ok = all(p["ok"] is not False for p in parts)
    return JSONResponse({"ready": ok, "parts": parts}, status_code=200 if ok else 503)


# ── WebSocket: live agent event stream ────────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        self.active.remove(ws)

    async def broadcast(self, message: str):
        dead = []
        for ws in self.active:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active.remove(ws)


manager = ConnectionManager()


@app.websocket("/ws/events")
async def websocket_events(ws: WebSocket):
    await manager.connect(ws)
    r = aioredis.from_url(REDIS_URL)
    pubsub = r.pubsub()
    await pubsub.subscribe("graphalpha:events")
    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                await manager.broadcast(message["data"])
    except WebSocketDisconnect:
        manager.disconnect(ws)
    finally:
        await pubsub.unsubscribe("graphalpha:events")
        await r.aclose()


@app.websocket("/ws/signals")
async def websocket_signals(ws: WebSocket):
    """Pushes latest signals every 5 seconds."""
    await manager.connect(ws)
    r = aioredis.from_url(REDIS_URL)
    try:
        while True:
            raw = await r.get("graphalpha:latest_signals")
            if raw:
                await ws.send_text(raw)
            await asyncio.sleep(5)
    except WebSocketDisconnect:
        manager.disconnect(ws)
    finally:
        await r.aclose()
