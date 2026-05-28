"""
models/db.py — SQLAlchemy ORM models.

Schema covers:
  - Users & API key storage (encrypted)
  - Trade journal (every executed trade)
  - Signals log (every generated signal, for ML retraining)
  - Portfolio snapshots
  - Backtest results
"""

from sqlalchemy import (
    Column, String, Float, Boolean, DateTime, Integer,
    ForeignKey, JSON, Enum as SAEnum, Text, Index,
)
from sqlalchemy.orm import DeclarativeBase, relationship
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime, timezone
import uuid
import enum


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# ── Users ─────────────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True)
    is_2fa_enabled = Column(Boolean, default=False)
    totp_secret = Column(String(64), nullable=True)   # Encrypted TOTP secret
    created_at = Column(DateTime(timezone=True), default=utcnow)
    last_login = Column(DateTime(timezone=True), nullable=True)

    api_keys = relationship("ExchangeApiKey", back_populates="user", cascade="all, delete")
    trades = relationship("Trade", back_populates="user", cascade="all, delete")
    strategies = relationship("Strategy", back_populates="user", cascade="all, delete")


class ExchangeApiKey(Base):
    """Encrypted exchange API keys — never stored in plaintext."""
    __tablename__ = "exchange_api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    exchange = Column(String(50), nullable=False)   # binance | bybit | okx
    label = Column(String(100), nullable=True)
    encrypted_api_key = Column(Text, nullable=False)    # AES-256 encrypted
    encrypted_secret = Column(Text, nullable=False)
    encrypted_passphrase = Column(Text, nullable=True)  # OKX only
    is_testnet = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    user = relationship("User", back_populates="api_keys")


# ── Signals ───────────────────────────────────────────────────────────────────

class SignalLog(Base):
    """
    Every generated signal is logged for ML feedback.
    After trade closes, outcome is filled in — used for retraining.
    """
    __tablename__ = "signal_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    symbol = Column(String(20), nullable=False, index=True)
    timeframe = Column(String(10), nullable=False)
    direction = Column(String(10), nullable=False)      # long | short | neutral
    confidence = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit_1 = Column(Float)
    take_profit_2 = Column(Float)
    take_profit_3 = Column(Float)
    risk_reward = Column(Float)
    strength = Column(String(20))
    reasoning = Column(Text)
    smc_confirmations = Column(JSON)
    indicator_confirmations = Column(JSON)
    ml_confidence = Column(Float, default=0.5)
    volume_confirmed = Column(Boolean, default=False)
    multi_tf_confirmed = Column(Boolean, default=False)

    # Outcome (filled after trade closes)
    outcome = Column(String(20), nullable=True)  # win | loss | breakeven | expired
    outcome_pnl_pct = Column(Float, nullable=True)
    max_adverse_excursion = Column(Float, nullable=True)

    generated_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    trade = relationship("Trade", back_populates="signal", uselist=False)

    __table_args__ = (
        Index("ix_signal_symbol_time", "symbol", "generated_at"),
    )


# ── Trades ────────────────────────────────────────────────────────────────────

class TradeStatus(str, enum.Enum):
    PENDING = "pending"
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class Trade(Base):
    """Full trade journal — every order from entry to exit."""
    __tablename__ = "trades"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    signal_id = Column(UUID(as_uuid=True), ForeignKey("signal_logs.id"), nullable=True)
    exchange = Column(String(50), nullable=False)
    symbol = Column(String(20), nullable=False, index=True)
    is_paper = Column(Boolean, default=True, nullable=False)
    direction = Column(String(10), nullable=False)
    status = Column(SAEnum(TradeStatus), default=TradeStatus.PENDING, index=True)

    # Sizing
    position_size_usd = Column(Float)
    position_size_units = Column(Float)
    leverage = Column(Float, default=1.0)

    # Prices
    entry_price = Column(Float)
    exit_price = Column(Float, nullable=True)
    stop_loss = Column(Float)
    take_profit = Column(Float)

    # Risk
    risk_amount_usd = Column(Float)
    risk_pct = Column(Float)
    risk_reward = Column(Float)
    drawdown_adjustment = Column(Float, default=1.0)

    # P&L
    realized_pnl_usd = Column(Float, nullable=True)
    realized_pnl_pct = Column(Float, nullable=True)
    fees_usd = Column(Float, default=0.0)

    # Exchange order IDs
    entry_order_id = Column(String(100), nullable=True)
    exit_order_id = Column(String(100), nullable=True)
    sl_order_id = Column(String(100), nullable=True)
    tp_order_id = Column(String(100), nullable=True)

    # Metadata
    notes = Column(Text, nullable=True)
    tags = Column(JSON, default=list)
    opened_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="trades")
    signal = relationship("SignalLog", back_populates="trade")


# ── Strategy ──────────────────────────────────────────────────────────────────

class Strategy(Base):
    """User-defined trading strategies (JSON config)."""
    __tablename__ = "strategies"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    config = Column(JSON, nullable=False)   # Indicator settings, filters, etc.
    is_active = Column(Boolean, default=False)
    is_paper_only = Column(Boolean, default=True)

    # Performance (updated after each backtest / live run)
    win_rate = Column(Float, nullable=True)
    profit_factor = Column(Float, nullable=True)
    sharpe_ratio = Column(Float, nullable=True)
    max_drawdown_pct = Column(Float, nullable=True)
    total_trades = Column(Integer, default=0)

    paper_trade_days = Column(Integer, default=0)    # Days run in paper mode
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="strategies")
    backtests = relationship("BacktestResult", back_populates="strategy", cascade="all, delete")


# ── Backtests ─────────────────────────────────────────────────────────────────

class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    strategy_id = Column(UUID(as_uuid=True), ForeignKey("strategies.id"), nullable=False)
    symbol = Column(String(20), nullable=False)
    timeframe = Column(String(10), nullable=False)
    start_date = Column(DateTime(timezone=True))
    end_date = Column(DateTime(timezone=True))

    # Performance metrics
    total_trades = Column(Integer, default=0)
    winning_trades = Column(Integer, default=0)
    losing_trades = Column(Integer, default=0)
    win_rate = Column(Float)
    total_return_pct = Column(Float)
    max_drawdown_pct = Column(Float)
    sharpe_ratio = Column(Float)
    sortino_ratio = Column(Float)
    profit_factor = Column(Float)
    avg_rr = Column(Float)

    # Monte Carlo
    mc_median_return = Column(Float, nullable=True)
    mc_worst_5pct = Column(Float, nullable=True)
    mc_best_5pct = Column(Float, nullable=True)

    trade_log = Column(JSON, default=list)  # Full list of backtest trades
    equity_curve = Column(JSON, default=list)  # [{date, equity}, ...]
    created_at = Column(DateTime(timezone=True), default=utcnow)

    strategy = relationship("Strategy", back_populates="backtests")
