"""
services/market_data/stream.py

Real-time market data streaming service.
Connects to exchange WebSocket feeds, normalises data across exchanges,
and publishes to Redis pub/sub for all subscribers (chart, signal engine, risk).

Architecture:
  Exchange WS → StreamManager → Redis pub/sub → FastAPI WS → Browser

Supported:
  Binance, Bybit, OKX (via CCXT pro / raw WS)
  Fallback: REST polling every N seconds if WS unavailable

Channels (Redis pub/sub):
  candle:{symbol}:{timeframe}      → OHLCV candle updates
  ticker:{symbol}                  → Best bid/ask + last price
  orderbook:{symbol}               → Top 10 levels
  trades:{symbol}                  → Individual trades
  liquidation:{symbol}             → Liquidation events (futures)
"""

import asyncio
import json
import time
from dataclasses import dataclass, asdict
from typing import Optional, Callable, AsyncGenerator
from collections import defaultdict
from loguru import logger
import websockets
import httpx


# ── Data models ───────────────────────────────────────────────────────────────

@dataclass
class Candle:
    symbol: str
    timeframe: str
    timestamp: int          # Unix ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_closed: bool = False  # True when candle is complete

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Ticker:
    symbol: str
    bid: float
    ask: float
    last: float
    volume_24h: float
    change_24h_pct: float
    timestamp: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class OrderBookLevel:
    price: float
    quantity: float


@dataclass
class OrderBook:
    symbol: str
    bids: list[OrderBookLevel]  # Sorted best (highest) first
    asks: list[OrderBookLevel]  # Sorted best (lowest) first
    timestamp: int

    @property
    def spread(self) -> float:
        if self.bids and self.asks:
            return self.asks[0].price - self.bids[0].price
        return 0.0

    @property
    def spread_pct(self) -> float:
        if self.bids and self.asks and self.bids[0].price > 0:
            return self.spread / self.bids[0].price * 100
        return 0.0

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "bids": [[b.price, b.quantity] for b in self.bids],
            "asks": [[a.price, a.quantity] for a in self.asks],
            "spread": round(self.spread, 6),
            "spread_pct": round(self.spread_pct, 4),
            "timestamp": self.timestamp,
        }


# ── Exchange WebSocket connectors ─────────────────────────────────────────────

class BinanceStream:
    """
    Connects to Binance WebSocket API (no auth required for public streams).
    Supports: klines (candles), bookTicker, depth, aggTrade
    """

    BASE_WS = "wss://stream.binance.com:9443/stream"

    TIMEFRAME_MAP = {
        "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m",
        "30m": "30m", "1h": "1h", "2h": "2h", "4h": "4h",
        "6h": "6h", "12h": "12h", "1d": "1d", "1w": "1w",
    }

    def __init__(self, symbols: list[str], timeframes: list[str]):
        self.symbols = [s.lower().replace("/", "") for s in symbols]
        self.timeframes = timeframes

    def _build_streams(self) -> str:
        streams = []
        for sym in self.symbols:
            for tf in self.timeframes:
                binance_tf = self.TIMEFRAME_MAP.get(tf, "1h")
                streams.append(f"{sym}@kline_{binance_tf}")
            streams.append(f"{sym}@bookTicker")
            streams.append(f"{sym}@aggTrade")
        return "/".join(streams)

    async def stream(self) -> AsyncGenerator[dict, None]:
        url = f"{self.BASE_WS}?streams={self._build_streams()}"
        retry_delay = 1

        while True:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=10) as ws:
                    logger.info(f"Binance WS connected: {len(self.symbols)} symbols")
                    retry_delay = 1

                    async for raw in ws:
                        try:
                            msg = json.loads(raw)
                            data = msg.get("data", msg)
                            stream_name = msg.get("stream", "")
                            yield {"stream": stream_name, "data": data}
                        except json.JSONDecodeError:
                            pass

            except (websockets.exceptions.ConnectionClosed,
                    websockets.exceptions.WebSocketException,
                    ConnectionRefusedError) as e:
                logger.warning(f"Binance WS disconnected: {e}. Retrying in {retry_delay}s...")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 60)

    @staticmethod
    def parse_kline(data: dict) -> Optional[Candle]:
        k = data.get("k")
        if not k:
            return None
        return Candle(
            symbol=data["s"],
            timeframe=k["i"],
            timestamp=k["t"],
            open=float(k["o"]),
            high=float(k["h"]),
            low=float(k["l"]),
            close=float(k["c"]),
            volume=float(k["v"]),
            is_closed=k["x"],
        )

    @staticmethod
    def parse_book_ticker(data: dict) -> Optional[Ticker]:
        try:
            return Ticker(
                symbol=data["s"],
                bid=float(data["b"]),
                ask=float(data["a"]),
                last=float(data["b"]),  # Best bid as proxy
                volume_24h=0.0,
                change_24h_pct=0.0,
                timestamp=int(time.time() * 1000),
            )
        except (KeyError, ValueError):
            return None


class BybitStream:
    """Bybit V5 WebSocket — spot + linear futures."""

    BASE_WS_SPOT = "wss://stream.bybit.com/v5/public/spot"
    BASE_WS_LINEAR = "wss://stream.bybit.com/v5/public/linear"

    TIMEFRAME_MAP = {
        "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30,
        "1h": 60, "2h": 120, "4h": 240, "1d": "D",
    }

    def __init__(self, symbols: list[str], timeframes: list[str], market: str = "linear"):
        self.symbols = [s.replace("/", "") for s in symbols]
        self.timeframes = timeframes
        self.ws_url = self.BASE_WS_LINEAR if market == "linear" else self.BASE_WS_SPOT

    def _subscribe_msg(self) -> dict:
        args = []
        for sym in self.symbols:
            for tf in self.timeframes:
                bybit_tf = self.TIMEFRAME_MAP.get(tf, 60)
                args.append(f"kline.{bybit_tf}.{sym}")
            args.append(f"orderbook.1.{sym}")
        return {"op": "subscribe", "args": args}

    async def stream(self) -> AsyncGenerator[dict, None]:
        retry_delay = 1
        while True:
            try:
                async with websockets.connect(self.ws_url, ping_interval=20) as ws:
                    await ws.send(json.dumps(self._subscribe_msg()))
                    logger.info(f"Bybit WS connected: {self.ws_url}")
                    retry_delay = 1

                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("op") == "pong" or msg.get("op") == "subscribe":
                            continue
                        yield msg

            except Exception as e:
                logger.warning(f"Bybit WS error: {e}. Retry in {retry_delay}s")
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 60)


# ── REST fallback poller ──────────────────────────────────────────────────────

class RESTPoller:
    """
    Polls Binance REST API as fallback when WebSocket unavailable.
    Use for less time-sensitive data (1h+ timeframes).
    """

    BASE = "https://api.binance.com"

    def __init__(self, symbols: list[str], timeframe: str = "1h", interval: int = 60):
        self.symbols = [s.replace("/", "").upper() for s in symbols]
        self.timeframe = timeframe
        self.interval = interval  # Poll every N seconds

    async def poll(self) -> AsyncGenerator[Candle, None]:
        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                for sym in self.symbols:
                    try:
                        resp = await client.get(
                            f"{self.BASE}/api/v3/klines",
                            params={"symbol": sym, "interval": self.timeframe, "limit": 2}
                        )
                        if resp.status_code == 200:
                            klines = resp.json()
                            if klines:
                                k = klines[-1]
                                yield Candle(
                                    symbol=sym, timeframe=self.timeframe,
                                    timestamp=k[0], open=float(k[1]),
                                    high=float(k[2]), low=float(k[3]),
                                    close=float(k[4]), volume=float(k[5]),
                                    is_closed=True,
                                )
                    except Exception as e:
                        logger.warning(f"REST poll error {sym}: {e}")

                await asyncio.sleep(self.interval)


# ── Stream manager ────────────────────────────────────────────────────────────

class StreamManager:
    """
    Orchestrates all WebSocket connections.
    Normalises data across exchanges.
    Publishes to callbacks (which then push to Redis and WebSocket clients).

    Usage:
        manager = StreamManager(
            symbols=["BTC/USDT", "ETH/USDT"],
            timeframes=["1m", "5m", "1h"],
            exchange="binance",
        )
        manager.on_candle(my_candle_handler)
        await manager.start()
    """

    def __init__(
        self,
        symbols: list[str],
        timeframes: list[str],
        exchange: str = "binance",
    ):
        self.symbols = symbols
        self.timeframes = timeframes
        self.exchange = exchange

        self._candle_callbacks: list[Callable] = []
        self._ticker_callbacks: list[Callable] = []
        self._orderbook_callbacks: list[Callable] = []

        # In-memory candle buffer (last 500 candles per symbol/timeframe)
        self.candle_buffer: dict[str, list[Candle]] = defaultdict(list)
        self.MAX_BUFFER = 500

        self._running = False

    def on_candle(self, callback: Callable):
        self._candle_callbacks.append(callback)

    def on_ticker(self, callback: Callable):
        self._ticker_callbacks.append(callback)

    def on_orderbook(self, callback: Callable):
        self._orderbook_callbacks.append(callback)

    async def start(self):
        self._running = True
        logger.info(f"StreamManager starting | exchange={self.exchange} | symbols={self.symbols}")

        if self.exchange == "binance":
            stream = BinanceStream(self.symbols, self.timeframes)
            await self._process_binance(stream)
        elif self.exchange == "bybit":
            stream = BybitStream(self.symbols, self.timeframes)
            await self._process_bybit(stream)
        else:
            logger.warning(f"Exchange {self.exchange} WS not implemented — using REST poller")
            poller = RESTPoller(self.symbols, self.timeframes[0])
            async for candle in poller.poll():
                await self._emit_candle(candle)

    async def stop(self):
        self._running = False

    async def _process_binance(self, stream: BinanceStream):
        async for msg in stream.stream():
            if not self._running:
                break
            stream_name = msg.get("stream", "")
            data = msg.get("data", {})

            if "@kline_" in stream_name:
                candle = BinanceStream.parse_kline(data)
                if candle:
                    await self._emit_candle(candle)
            elif "@bookTicker" in stream_name:
                ticker = BinanceStream.parse_book_ticker(data)
                if ticker:
                    await self._emit_ticker(ticker)

    async def _process_bybit(self, stream: BybitStream):
        async for msg in stream.stream():
            if not self._running:
                break
            topic = msg.get("topic", "")
            data = msg.get("data", {})

            if topic.startswith("kline."):
                for bar in (data if isinstance(data, list) else [data]):
                    sym = topic.split(".")[-1]
                    tf_raw = topic.split(".")[1]
                    candle = Candle(
                        symbol=sym,
                        timeframe=tf_raw,
                        timestamp=bar.get("start", 0),
                        open=float(bar.get("open", 0)),
                        high=float(bar.get("high", 0)),
                        low=float(bar.get("low", 0)),
                        close=float(bar.get("close", 0)),
                        volume=float(bar.get("volume", 0)),
                        is_closed=bar.get("confirm", False),
                    )
                    await self._emit_candle(candle)

    async def _emit_candle(self, candle: Candle):
        key = f"{candle.symbol}:{candle.timeframe}"
        buf = self.candle_buffer[key]
        if buf and buf[-1].timestamp == candle.timestamp:
            buf[-1] = candle  # Update current candle
        else:
            buf.append(candle)
            if len(buf) > self.MAX_BUFFER:
                buf.pop(0)

        for cb in self._candle_callbacks:
            try:
                if asyncio.iscoroutinefunction(cb):
                    await cb(candle)
                else:
                    cb(candle)
            except Exception as e:
                logger.error(f"Candle callback error: {e}")

    async def _emit_ticker(self, ticker: Ticker):
        for cb in self._ticker_callbacks:
            try:
                if asyncio.iscoroutinefunction(cb):
                    await cb(ticker)
                else:
                    cb(ticker)
            except Exception as e:
                logger.error(f"Ticker callback error: {e}")

    def get_candle_buffer(self, symbol: str, timeframe: str) -> list[Candle]:
        return self.candle_buffer.get(f"{symbol}:{timeframe}", [])
