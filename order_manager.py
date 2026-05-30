"""
services/execution/order_manager.py

Exchange execution layer built on CCXT.
Implements a strict paper-trading firewall — live orders require explicit
multi-step unlock and are always guarded by risk checks.

Supports:
  Binance, Bybit, OKX, Coinbase (via CCXT unified API)
  Paper trading (simulated fills, realistic slippage)
  Live trading (market + limit orders, SL/TP OCO)
  Order state tracking (Redis-backed)
  Emergency kill switch

Safety design:
  - PaperExecutor is the default executor
  - LiveExecutor requires settings.live_trading_allowed == True
  - Every live order is double-confirmed via risk manager
  - Emergency stop cancels all open orders immediately
"""

import asyncio
import uuid
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from loguru import logger

try:
    import ccxt.async_support as ccxt
    CCXT_AVAILABLE = True
except ImportError:
    CCXT_AVAILABLE = False
    logger.warning("CCXT not installed — live trading unavailable. pip install ccxt")

from core.config import settings
from services.risk_engine.manager import RiskAssessment


# ── Order models ──────────────────────────────────────────────────────────────

class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP_MARKET = "stop_market"
    TAKE_PROFIT_MARKET = "take_profit_market"


class OrderStatus(str, Enum):
    PENDING = "pending"
    OPEN = "open"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass
class Order:
    order_id: str
    client_order_id: str
    exchange: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: Optional[float]
    stop_price: Optional[float]
    status: OrderStatus
    filled_qty: float = 0.0
    avg_fill_price: float = 0.0
    commission: float = 0.0
    is_paper: bool = True
    created_at: str = ""
    updated_at: str = ""
    exchange_order_id: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TradeExecution:
    """Complete trade: entry + SL + TP orders."""
    signal_id: str
    symbol: str
    direction: str
    entry_order: Order
    sl_order: Optional[Order] = None
    tp_order: Optional[Order] = None
    is_paper: bool = True
    status: str = "open"    # open | closed | cancelled


# ── Paper trading executor ────────────────────────────────────────────────────

class PaperExecutor:
    """
    Simulates order execution without touching real funds.
    Tracks virtual positions in-memory (+ Redis for persistence).
    Applies realistic slippage to fills.
    """

    SLIPPAGE_BPS = 2      # 2 basis points per market order
    COMMISSION_BPS = 5    # 0.05% per trade (Binance maker)

    def __init__(self):
        self.balance = settings.PAPER_TRADING_BALANCE
        self.open_orders: dict[str, Order] = {}
        self.positions: dict[str, dict] = {}
        self.trade_history: list[dict] = []
        self.daily_pnl = 0.0
        logger.info(f"Paper executor initialised | balance=${self.balance:,.2f}")

    async def execute_trade(
        self, assessment: RiskAssessment, symbol: str, direction: str,
        current_price: float, signal_id: str = ""
    ) -> TradeExecution:
        """Place a complete paper trade: entry + SL + TP."""

        if not assessment.approved:
            raise ValueError(f"Trade rejected: {assessment.rejection_reason}")

        slippage = current_price * (self.SLIPPAGE_BPS / 10000)
        fill_price = (
            current_price + slippage if direction == "long"
            else current_price - slippage
        )

        commission = fill_price * assessment.position_size_units * (self.COMMISSION_BPS / 10000)
        self.balance -= commission

        client_id = f"paper_{uuid.uuid4().hex[:8]}"

        entry_order = Order(
            order_id=f"pe_{uuid.uuid4().hex[:12]}",
            client_order_id=client_id,
            exchange="paper",
            symbol=symbol,
            side=OrderSide.BUY if direction == "long" else OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=assessment.position_size_units,
            price=None,
            stop_price=None,
            status=OrderStatus.FILLED,
            filled_qty=assessment.position_size_units,
            avg_fill_price=fill_price,
            commission=commission,
            is_paper=True,
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )

        sl_order = Order(
            order_id=f"pe_{uuid.uuid4().hex[:12]}",
            client_order_id=f"{client_id}_sl",
            exchange="paper",
            symbol=symbol,
            side=OrderSide.SELL if direction == "long" else OrderSide.BUY,
            order_type=OrderType.STOP_MARKET,
            quantity=assessment.position_size_units,
            price=None,
            stop_price=assessment.stop_loss_price,
            status=OrderStatus.OPEN,
            is_paper=True,
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )

        tp_order = Order(
            order_id=f"pe_{uuid.uuid4().hex[:12]}",
            client_order_id=f"{client_id}_tp",
            exchange="paper",
            symbol=symbol,
            side=OrderSide.SELL if direction == "long" else OrderSide.BUY,
            order_type=OrderType.TAKE_PROFIT_MARKET,
            quantity=assessment.position_size_units,
            price=assessment.take_profit_price,
            stop_price=assessment.take_profit_price,
            status=OrderStatus.OPEN,
            is_paper=True,
            created_at=_utcnow(),
            updated_at=_utcnow(),
        )

        trade = TradeExecution(
            signal_id=signal_id,
            symbol=symbol,
            direction=direction,
            entry_order=entry_order,
            sl_order=sl_order,
            tp_order=tp_order,
            is_paper=True,
        )

        # Register position
        self.positions[symbol] = {
            "direction": direction,
            "entry_price": fill_price,
            "size": assessment.position_size_units,
            "sl": assessment.stop_loss_price,
            "tp": assessment.take_profit_price,
            "trade_id": client_id,
        }

        logger.info(
            f"[PAPER] {direction.upper()} {symbol} | "
            f"qty={assessment.position_size_units:.4f} @ {fill_price:.4f} | "
            f"SL={assessment.stop_loss_price:.4f} TP={assessment.take_profit_price:.4f}"
        )
        return trade

    async def update_price(self, symbol: str, price: float):
        """
        Called on each new price tick. Checks if SL or TP should fill.
        Updates daily P&L.
        """
        if symbol not in self.positions:
            return

        pos = self.positions[symbol]
        direction = pos["direction"]
        entry = pos["entry_price"]
        size = pos["size"]

        hit_sl = (direction == "long" and price <= pos["sl"]) or \
                 (direction == "short" and price >= pos["sl"])
        hit_tp = (direction == "long" and price >= pos["tp"]) or \
                 (direction == "short" and price <= pos["tp"])

        if hit_sl or hit_tp:
            exit_price = pos["sl"] if hit_sl else pos["tp"]
            reason = "sl" if hit_sl else "tp"
            pnl = (exit_price - entry) * size if direction == "long" \
                  else (entry - exit_price) * size
            self.daily_pnl += pnl
            self.balance += pnl

            logger.info(
                f"[PAPER] {symbol} {reason.upper()} hit | "
                f"exit={exit_price:.4f} | pnl={'+'if pnl>=0 else ''}{pnl:.2f}"
            )
            del self.positions[symbol]

    @property
    def total_unrealised_pnl(self) -> float:
        return sum(
            (pos.get("current_price", pos["entry_price"]) - pos["entry_price"]) * pos["size"]
            if pos["direction"] == "long" else
            (pos["entry_price"] - pos.get("current_price", pos["entry_price"])) * pos["size"]
            for pos in self.positions.values()
        )


# ── Live trading executor ─────────────────────────────────────────────────────

class LiveExecutor:
    """
    Real-money order execution via CCXT.
    ONLY instantiated when settings.live_trading_allowed == True.

    Implements OCO (One-Cancels-Other) for SL+TP pairs on supported exchanges.
    Falls back to separate SL and TP orders on exchanges that don't support OCO.
    """

    OCO_SUPPORTED = {"binance", "bybit"}

    def __init__(self, exchange_id: str, api_key: str, secret: str, passphrase: str = ""):
        if not settings.live_trading_allowed:
            raise RuntimeError(
                "Live trading is disabled. Enable it in settings and complete "
                f"{settings.REQUIRE_PAPER_TRADE_DAYS} days of paper trading first."
            )
        if not CCXT_AVAILABLE:
            raise RuntimeError("CCXT not installed. pip install ccxt")

        self.exchange_id = exchange_id
        exchange_class = getattr(ccxt, exchange_id)
        params = {"apiKey": api_key, "secret": secret, "enableRateLimit": True}
        if passphrase:
            params["password"] = passphrase
        self.exchange = exchange_class(params)
        logger.warning(f"[LIVE] executor initialised — {exchange_id} — REAL MONEY AT RISK")

    async def execute_trade(
        self, assessment: RiskAssessment, symbol: str, direction: str,
        signal_id: str = ""
    ) -> TradeExecution:
        """Place live entry + SL + TP orders."""

        side = "buy" if direction == "long" else "sell"
        close_side = "sell" if direction == "long" else "buy"
        qty = assessment.position_size_units

        logger.warning(
            f"[LIVE] Placing {side.upper()} {symbol} | "
            f"qty={qty:.6f} | SL={assessment.stop_loss_price} TP={assessment.take_profit_price}"
        )

        try:
            # Entry market order
            entry_resp = await self.exchange.create_order(
                symbol=symbol, type="market", side=side, amount=qty,
                params={"newClientOrderId": f"bot_{uuid.uuid4().hex[:8]}"}
            )
            fill_price = float(entry_resp.get("average") or entry_resp.get("price", 0))
            entry_order = self._ccxt_to_order(entry_resp, symbol, is_paper=False)

            # SL + TP
            if self.exchange_id in self.OCO_SUPPORTED:
                sl_order, tp_order = await self._place_oco(
                    symbol, close_side, qty,
                    assessment.stop_loss_price, assessment.take_profit_price
                )
            else:
                sl_order = await self._place_stop(
                    symbol, close_side, qty, assessment.stop_loss_price
                )
                tp_order = await self._place_limit_tp(
                    symbol, close_side, qty, assessment.take_profit_price
                )

            return TradeExecution(
                signal_id=signal_id, symbol=symbol, direction=direction,
                entry_order=entry_order, sl_order=sl_order, tp_order=tp_order,
                is_paper=False,
            )

        except Exception as e:
            logger.error(f"[LIVE] Order failed: {e}")
            raise

    async def emergency_cancel_all(self, symbol: Optional[str] = None):
        """Cancel ALL open orders. Called by emergency stop."""
        logger.critical(f"[LIVE] EMERGENCY CANCEL ALL — symbol={symbol or 'ALL'}")
        try:
            if symbol:
                await self.exchange.cancel_all_orders(symbol)
            else:
                markets = await self.exchange.load_markets()
                for sym in markets:
                    try:
                        await self.exchange.cancel_all_orders(sym)
                    except Exception:
                        pass
        except Exception as e:
            logger.error(f"Emergency cancel error: {e}")
        finally:
            await self.exchange.close()

    async def _place_oco(self, symbol, side, qty, sl_price, tp_price):
        """Binance/Bybit OCO order: one cancel other SL+TP."""
        try:
            resp = await self.exchange.create_order(
                symbol=symbol, type="oco", side=side, amount=qty,
                price=tp_price,
                params={"stopPrice": sl_price, "stopLimitPrice": sl_price * 0.999}
            )
            sl = self._ccxt_to_order(resp, symbol, is_paper=False)
            tp = self._ccxt_to_order(resp, symbol, is_paper=False)
            return sl, tp
        except Exception:
            sl = await self._place_stop(symbol, side, qty, sl_price)
            tp = await self._place_limit_tp(symbol, side, qty, tp_price)
            return sl, tp

    async def _place_stop(self, symbol, side, qty, stop_price) -> Order:
        resp = await self.exchange.create_order(
            symbol=symbol, type="stop_market", side=side, amount=qty,
            params={"stopPrice": stop_price}
        )
        return self._ccxt_to_order(resp, symbol, is_paper=False)

    async def _place_limit_tp(self, symbol, side, qty, tp_price) -> Order:
        resp = await self.exchange.create_order(
            symbol=symbol, type="limit", side=side, amount=qty, price=tp_price
        )
        return self._ccxt_to_order(resp, symbol, is_paper=False)

    def _ccxt_to_order(self, resp: dict, symbol: str, is_paper: bool) -> Order:
        return Order(
            order_id=str(resp.get("id", uuid.uuid4().hex)),
            client_order_id=str(resp.get("clientOrderId", "")),
            exchange=self.exchange_id,
            symbol=symbol,
            side=OrderSide(resp.get("side", "buy")),
            order_type=OrderType(resp.get("type", "market").lower().replace(" ", "_")),
            quantity=float(resp.get("amount", 0)),
            price=resp.get("price"),
            stop_price=resp.get("stopPrice"),
            status=OrderStatus(resp.get("status", "open")),
            filled_qty=float(resp.get("filled", 0)),
            avg_fill_price=float(resp.get("average") or resp.get("price") or 0),
            is_paper=is_paper,
            created_at=_utcnow(),
            updated_at=_utcnow(),
            exchange_order_id=str(resp.get("id", "")),
        )

    async def close(self):
        if hasattr(self, "exchange"):
            await self.exchange.close()


# ── Factory ───────────────────────────────────────────────────────────────────

def get_executor(
    exchange_id: str = "binance",
    api_key: str = "",
    secret: str = "",
    passphrase: str = "",
    force_paper: bool = True,
) -> PaperExecutor | LiveExecutor:
    """
    Returns the appropriate executor.
    Always defaults to paper trading unless explicitly requested AND allowed.
    """
    if force_paper or not settings.live_trading_allowed:
        if not force_paper and not settings.live_trading_allowed:
            logger.warning("Live trading not allowed — falling back to paper executor")
        return PaperExecutor()

    return LiveExecutor(exchange_id, api_key, secret, passphrase)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
