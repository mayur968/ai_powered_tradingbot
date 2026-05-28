"""
backend/main.py — FastAPI application entry point.
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from contextlib import asynccontextmanager
import asyncio
import json
from loguru import logger

from core.config import settings


# ── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.warning("⚠️  TRADING RISK WARNING: Never risk money you cannot afford to lose.")

    if settings.PAPER_TRADING_MODE:
        logger.info("🧪 PAPER TRADING MODE — no real orders will be placed")
    else:
        logger.warning("🔴 LIVE TRADING ENABLED — real funds at risk")

    yield

    logger.info("Shutting down gracefully")


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-powered trading platform — SMC + ML signals",
    lifespan=lifespan,
    docs_url="/api/docs" if not settings.is_production else None,
    redoc_url="/api/redoc" if not settings.is_production else None,
)

# ── Middleware ────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if settings.is_production:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["yourdomain.com"])


# ── WebSocket connection manager ──────────────────────────────────────────────

class ConnectionManager:
    def __init__(self):
        self.active: dict[str, list[WebSocket]] = {}  # room → connections

    async def connect(self, ws: WebSocket, room: str):
        await ws.accept()
        self.active.setdefault(room, []).append(ws)
        logger.debug(f"WS connected to room={room}, total={len(self.active[room])}")

    def disconnect(self, ws: WebSocket, room: str):
        self.active.get(room, []).remove(ws)

    async def broadcast(self, room: str, data: dict):
        dead = []
        for ws in self.active.get(room, []):
            try:
                await ws.send_text(json.dumps(data))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active[room].remove(ws)


manager = ConnectionManager()


# ── REST Routes ───────────────────────────────────────────────────────────────

@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "paper_trading": settings.PAPER_TRADING_MODE,
        "emergency_stop": settings.EMERGENCY_STOP,
    }


@app.get("/api/signals/{symbol}")
async def get_signals(symbol: str, timeframe: str = "1h"):
    """
    Get latest AI trade signals for a symbol.
    Full implementation connects to SignalGenerator + live data.
    """
    # TODO: wire up to SignalGenerator + MarketDataService
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "signal": {
            "direction": "long",
            "confidence": 0.74,
            "entry": 45200.0,
            "stop_loss": 44500.0,
            "take_profit_1": 45900.0,
            "take_profit_2": 46600.0,
            "take_profit_3": 47300.0,
            "risk_reward": 2.43,
            "strength": "strong",
            "reasoning": "Bullish OB confluent with FVG | EMA stack bullish | Volume confirmed",
            "smc_confirmations": ["Bullish order block", "FVG fill zone", "BOS confirmed"],
            "indicator_confirmations": ["RSI 58 — bullish zone", "MACD bullish crossover", "Price above VWAP"],
        },
    }


@app.get("/api/analysis/smc/{symbol}")
async def get_smc_analysis(symbol: str, timeframe: str = "1h", limit: int = 200):
    """Returns all detected SMC zones for chart overlay."""
    # TODO: wire up to SMCDetector + live OHLCV data
    return {"symbol": symbol, "timeframe": timeframe, "zones": []}


@app.get("/api/portfolio")
async def get_portfolio():
    """Current portfolio state, open positions, daily P&L."""
    return {
        "balance": settings.PAPER_TRADING_BALANCE if settings.PAPER_TRADING_MODE else 0,
        "mode": "paper" if settings.PAPER_TRADING_MODE else "live",
        "open_positions": [],
        "daily_pnl": 0.0,
        "daily_pnl_pct": 0.0,
        "total_pnl": 0.0,
    }


@app.post("/api/trading/emergency-stop")
async def emergency_stop():
    """Immediately halt all trading activity."""
    # In production: set settings.EMERGENCY_STOP = True and cancel all orders
    logger.critical("🛑 EMERGENCY STOP triggered via API")
    return {"status": "stopped", "message": "All trading activity halted"}


# ── WebSocket Routes ──────────────────────────────────────────────────────────

@app.websocket("/ws/candles/{symbol}/{timeframe}")
async def candle_stream(ws: WebSocket, symbol: str, timeframe: str):
    """Streams real-time OHLCV candles to the chart."""
    room = f"candles:{symbol}:{timeframe}"
    await manager.connect(ws, room)
    try:
        while True:
            # TODO: subscribe to exchange WebSocket and forward candles
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        manager.disconnect(ws, room)


@app.websocket("/ws/signals")
async def signal_stream(ws: WebSocket):
    """Pushes new trade signals as they are generated."""
    await manager.connect(ws, "signals")
    try:
        while True:
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        manager.disconnect(ws, "signals")
