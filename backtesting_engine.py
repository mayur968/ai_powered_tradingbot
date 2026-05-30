"""
services/backtesting/engine.py

Vectorised backtesting engine with:
  - Multi-timeframe historical replay
  - Position management (entry, SL, TP, trailing stop)
  - Realistic costs (spread, commission, slippage)
  - Performance metrics: Sharpe, Sortino, Calmar, profit factor, win rate
  - Monte Carlo simulation for statistical robustness
  - Equity curve + full trade log output

Usage:
    engine = BacktestEngine(strategy=MyStrategy(), config=BacktestConfig())
    result = engine.run(df, symbol="BTCUSDT", timeframe="1h")
    print(result.summary())
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol
from enum import Enum
import math
import random


# ── Config ────────────────────────────────────────────────────────────────────

@dataclass
class BacktestConfig:
    initial_capital: float = 10_000.0
    commission_pct: float = 0.05        # 0.05% per trade (maker fee)
    slippage_pct: float = 0.02          # 0.02% slippage on market orders
    spread_pct: float = 0.01            # 0.01% bid-ask spread
    leverage: float = 1.0
    risk_pct_per_trade: float = 1.5     # % of equity at risk per trade
    max_open_positions: int = 3
    allow_short: bool = True
    use_trailing_stop: bool = False
    trailing_stop_pct: float = 2.0      # Trailing distance as % of entry
    min_rr: float = 1.5                 # Minimum R:R to take a trade
    position_sizing: str = "fixed_risk" # "fixed_risk" | "fixed_size" | "kelly"
    monte_carlo_runs: int = 1000
    risk_free_rate: float = 0.045       # 4.5% annual (for Sharpe)


# ── Trade record ──────────────────────────────────────────────────────────────

class TradeOutcome(str, Enum):
    WIN = "win"
    LOSS = "loss"
    BREAKEVEN = "breakeven"
    OPEN = "open"


@dataclass
class BacktestTrade:
    trade_id: int
    direction: str            # "long" | "short"
    entry_bar: int
    entry_price: float
    stop_loss: float
    take_profit: float
    position_size: float      # Units of asset
    risk_amount: float        # Capital at risk

    exit_bar: Optional[int] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None  # "tp" | "sl" | "trailing_sl" | "eod" | "signal"
    outcome: TradeOutcome = TradeOutcome.OPEN

    gross_pnl: float = 0.0
    commission: float = 0.0
    net_pnl: float = 0.0
    pnl_pct: float = 0.0
    max_adverse_excursion: float = 0.0   # MAE — worst drawdown during trade
    max_favourable_excursion: float = 0.0  # MFE — best unrealised gain

    @property
    def duration_bars(self) -> Optional[int]:
        if self.exit_bar is not None:
            return self.exit_bar - self.entry_bar
        return None


# ── Strategy protocol ─────────────────────────────────────────────────────────

class Strategy(Protocol):
    """
    Implement this interface to plug any strategy into the backtester.

    generate_signal(df, i) → dict | None
        Called on each bar. Return a signal dict or None.
        Signal dict: {
            "direction": "long" | "short",
            "entry": float,
            "stop_loss": float,
            "take_profit": float,
            "confidence": float  (0–1)
        }
    """
    def generate_signal(self, df: pd.DataFrame, i: int) -> Optional[dict]:
        ...


# ── Results ───────────────────────────────────────────────────────────────────

@dataclass
class BacktestResult:
    config: BacktestConfig
    symbol: str
    timeframe: str
    start_date: str
    end_date: str
    trades: list[BacktestTrade]
    equity_curve: list[float]

    # Performance metrics (computed on init)
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    profit_factor: float = 0.0
    total_return_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    avg_rr_achieved: float = 0.0
    avg_trade_duration: float = 0.0

    # Monte Carlo results
    mc_median_return: float = 0.0
    mc_5th_percentile: float = 0.0
    mc_95th_percentile: float = 0.0
    mc_ruin_probability: float = 0.0   # % of runs ending below -50%

    def __post_init__(self):
        self._compute_metrics()

    def _compute_metrics(self):
        closed = [t for t in self.trades if t.outcome != TradeOutcome.OPEN]
        if not closed:
            return

        self.total_trades = len(closed)
        self.winning_trades = sum(1 for t in closed if t.outcome == TradeOutcome.WIN)
        self.losing_trades = sum(1 for t in closed if t.outcome == TradeOutcome.LOSS)
        self.win_rate = self.winning_trades / self.total_trades if self.total_trades else 0

        wins = [t.net_pnl for t in closed if t.net_pnl > 0]
        losses = [t.net_pnl for t in closed if t.net_pnl < 0]

        self.avg_win = np.mean(wins) if wins else 0
        self.avg_loss = abs(np.mean(losses)) if losses else 0
        gross_wins = sum(wins)
        gross_losses = abs(sum(losses))
        self.profit_factor = gross_wins / gross_losses if gross_losses > 0 else float("inf")

        initial = self.config.initial_capital
        final = self.equity_curve[-1] if self.equity_curve else initial
        self.total_return_pct = (final - initial) / initial * 100

        # Max drawdown
        eq = np.array(self.equity_curve)
        peak = np.maximum.accumulate(eq)
        drawdowns = (eq - peak) / peak * 100
        self.max_drawdown_pct = abs(float(np.min(drawdowns)))

        # Daily returns for risk metrics
        returns = np.diff(eq) / eq[:-1]
        rf_daily = (1 + self.config.risk_free_rate) ** (1 / 252) - 1
        excess = returns - rf_daily

        if len(excess) > 1 and np.std(excess) > 0:
            self.sharpe_ratio = float(np.mean(excess) / np.std(excess) * math.sqrt(252))

        downside = returns[returns < rf_daily] - rf_daily
        if len(downside) > 1 and np.std(downside) > 0:
            self.sortino_ratio = float(np.mean(excess) / np.std(downside) * math.sqrt(252))

        if self.max_drawdown_pct > 0:
            annual_return = (final / initial) ** (252 / max(len(eq), 1)) - 1
            self.calmar_ratio = annual_return / (self.max_drawdown_pct / 100)

        durations = [t.duration_bars for t in closed if t.duration_bars is not None]
        self.avg_trade_duration = float(np.mean(durations)) if durations else 0

        rr_achieved = []
        for t in closed:
            risk = abs(t.entry_price - t.stop_loss)
            if risk > 0:
                rr_achieved.append(t.net_pnl / t.risk_amount)
        self.avg_rr_achieved = float(np.mean(rr_achieved)) if rr_achieved else 0

    def summary(self) -> str:
        lines = [
            f"{'='*50}",
            f"Backtest: {self.symbol} {self.timeframe}  {self.start_date} → {self.end_date}",
            f"{'='*50}",
            f"  Total trades       : {self.total_trades}",
            f"  Win rate           : {self.win_rate:.1%}",
            f"  Profit factor      : {self.profit_factor:.2f}",
            f"  Total return       : {self.total_return_pct:+.2f}%",
            f"  Max drawdown       : {self.max_drawdown_pct:.2f}%",
            f"  Sharpe ratio       : {self.sharpe_ratio:.2f}",
            f"  Sortino ratio      : {self.sortino_ratio:.2f}",
            f"  Calmar ratio       : {self.calmar_ratio:.2f}",
            f"  Avg R:R achieved   : {self.avg_rr_achieved:.2f}",
            f"  Avg trade duration : {self.avg_trade_duration:.0f} bars",
            f"{'='*50}",
            f"  MC median return   : {self.mc_median_return:+.2f}%",
            f"  MC 5th percentile  : {self.mc_5th_percentile:+.2f}%",
            f"  MC 95th percentile : {self.mc_95th_percentile:+.2f}%",
            f"  MC ruin probability: {self.mc_ruin_probability:.1f}%",
            f"{'='*50}",
        ]
        return "\n".join(lines)


# ── Engine ────────────────────────────────────────────────────────────────────

class BacktestEngine:
    """
    Event-driven backtester that replays bars one at a time.

    Supports:
      - Long and short positions
      - Fixed-risk position sizing (risk % of equity)
      - Stop-loss, take-profit, trailing stop management
      - Multi-position management
      - Realistic cost model (commission + slippage + spread)
      - Monte Carlo simulation on trade sequence

    Usage:
        result = BacktestEngine(strategy, config).run(df, "BTCUSDT", "1h")
    """

    def __init__(self, strategy: Strategy, config: BacktestConfig = None):
        self.strategy = strategy
        self.config = config or BacktestConfig()

    def run(
        self,
        df: pd.DataFrame,
        symbol: str = "UNKNOWN",
        timeframe: str = "1h",
        warmup_bars: int = 200,   # Bars needed for indicator warmup
    ) -> BacktestResult:
        df = df.copy().reset_index(drop=True)
        n = len(df)

        equity = self.config.initial_capital
        equity_curve = [equity]
        open_positions: list[BacktestTrade] = []
        closed_trades: list[BacktestTrade] = []
        trade_counter = 0

        for i in range(warmup_bars, n):
            bar = df.iloc[i]
            current_price = bar["close"]
            current_high = bar["high"]
            current_low = bar["low"]

            # ── Manage open positions ─────────────────────────────────────

            still_open = []
            for pos in open_positions:
                # Update MAE / MFE
                if pos.direction == "long":
                    unrealised = (current_price - pos.entry_price) * pos.position_size
                    pos.max_adverse_excursion = min(
                        pos.max_adverse_excursion,
                        (current_low - pos.entry_price) * pos.position_size
                    )
                    pos.max_favourable_excursion = max(
                        pos.max_favourable_excursion,
                        (current_high - pos.entry_price) * pos.position_size
                    )
                else:
                    unrealised = (pos.entry_price - current_price) * pos.position_size
                    pos.max_adverse_excursion = min(
                        pos.max_adverse_excursion,
                        (pos.entry_price - current_high) * pos.position_size
                    )

                # Trailing stop adjustment
                if self.config.use_trailing_stop and pos.direction == "long":
                    trail_stop = current_high * (1 - self.config.trailing_stop_pct / 100)
                    pos.stop_loss = max(pos.stop_loss, trail_stop)

                # Check TP/SL hits (use bar high/low for realism)
                exit_price = None
                exit_reason = None

                if pos.direction == "long":
                    if current_low <= pos.stop_loss:
                        exit_price = pos.stop_loss
                        exit_reason = "sl"
                    elif current_high >= pos.take_profit:
                        exit_price = pos.take_profit
                        exit_reason = "tp"
                else:  # short
                    if current_high >= pos.stop_loss:
                        exit_price = pos.stop_loss
                        exit_reason = "sl"
                    elif current_low <= pos.take_profit:
                        exit_price = pos.take_profit
                        exit_reason = "tp"

                if exit_price is not None:
                    equity += self._close_position(pos, exit_price, exit_reason, i)
                    closed_trades.append(pos)
                else:
                    still_open.append(pos)

            open_positions = still_open

            # ── Generate new signal ───────────────────────────────────────

            if len(open_positions) < self.config.max_open_positions:
                signal = self.strategy.generate_signal(df, i)

                if signal and self._signal_valid(signal):
                    risk = abs(signal["entry"] - signal["stop_loss"])
                    reward = abs(signal["take_profit"] - signal["entry"])
                    rr = reward / risk if risk > 0 else 0

                    if rr >= self.config.min_rr:
                        size = self._position_size(equity, risk)
                        cost = self._entry_cost(signal["entry"], size)
                        equity -= cost

                        trade_counter += 1
                        pos = BacktestTrade(
                            trade_id=trade_counter,
                            direction=signal["direction"],
                            entry_bar=i,
                            entry_price=signal["entry"],
                            stop_loss=signal["stop_loss"],
                            take_profit=signal["take_profit"],
                            position_size=size,
                            risk_amount=risk * size,
                        )
                        open_positions.append(pos)

            equity_curve.append(equity + sum(
                (current_price - p.entry_price) * p.position_size
                if p.direction == "long"
                else (p.entry_price - current_price) * p.position_size
                for p in open_positions
            ))

        # Close any remaining positions at last bar price
        last_price = df["close"].iloc[-1]
        for pos in open_positions:
            equity += self._close_position(pos, last_price, "eod", n - 1)
            closed_trades.append(pos)

        result = BacktestResult(
            config=self.config,
            symbol=symbol,
            timeframe=timeframe,
            start_date=str(df.index[warmup_bars]) if hasattr(df.index[0], "__str__") else str(warmup_bars),
            end_date=str(df.index[-1]) if hasattr(df.index[0], "__str__") else str(n - 1),
            trades=closed_trades,
            equity_curve=equity_curve,
        )

        self._run_monte_carlo(result)
        return result

    def _signal_valid(self, signal: dict) -> bool:
        required = {"direction", "entry", "stop_loss", "take_profit"}
        if not required.issubset(signal.keys()):
            return False
        if not self.config.allow_short and signal["direction"] == "short":
            return False
        if signal.get("confidence", 1.0) < 0.50:
            return False
        return True

    def _position_size(self, equity: float, risk_per_unit: float) -> float:
        if self.config.position_sizing == "fixed_risk":
            risk_capital = equity * (self.config.risk_pct_per_trade / 100)
            return risk_capital / max(risk_per_unit, 0.001)
        return equity * 0.01  # Fixed 1% fallback

    def _entry_cost(self, price: float, size: float) -> float:
        notional = price * size
        cost = (
            notional * (self.config.commission_pct / 100)
            + notional * (self.config.slippage_pct / 100)
            + notional * (self.config.spread_pct / 100) * 0.5
        )
        return cost

    def _close_position(
        self, pos: BacktestTrade, exit_price: float, reason: str, bar: int
    ) -> float:
        pos.exit_bar = bar
        pos.exit_price = exit_price
        pos.exit_reason = reason

        if pos.direction == "long":
            gross = (exit_price - pos.entry_price) * pos.position_size
        else:
            gross = (pos.entry_price - exit_price) * pos.position_size

        notional = exit_price * pos.position_size
        commission = notional * (self.config.commission_pct / 100)
        net = gross - commission

        pos.gross_pnl = gross
        pos.commission = commission
        pos.net_pnl = net
        pos.pnl_pct = net / (pos.entry_price * pos.position_size) * 100

        if net > 0:
            pos.outcome = TradeOutcome.WIN
        elif net < 0:
            pos.outcome = TradeOutcome.LOSS
        else:
            pos.outcome = TradeOutcome.BREAKEVEN

        return net

    def _run_monte_carlo(self, result: BacktestResult):
        """
        Shuffle the sequence of trade P&Ls N times and simulate alternative
        equity paths. Gives distribution of outcomes — useful for testing if
        strategy edge is real or just a lucky trade sequence.
        """
        closed = [t for t in result.trades if t.outcome != TradeOutcome.OPEN]
        if len(closed) < 5:
            return

        pnl_list = [t.net_pnl for t in closed]
        terminal_returns = []

        for _ in range(self.config.monte_carlo_runs):
            shuffled = random.sample(pnl_list, len(pnl_list))
            equity = self.config.initial_capital
            for pnl in shuffled:
                equity += pnl
            ret = (equity - self.config.initial_capital) / self.config.initial_capital * 100
            terminal_returns.append(ret)

        terminal_returns.sort()
        n = len(terminal_returns)
        result.mc_median_return = float(np.median(terminal_returns))
        result.mc_5th_percentile = float(terminal_returns[int(n * 0.05)])
        result.mc_95th_percentile = float(terminal_returns[int(n * 0.95)])
        result.mc_ruin_probability = (
            sum(1 for r in terminal_returns if r <= -50) / n * 100
        )

    def walk_forward(
        self,
        df: pd.DataFrame,
        symbol: str,
        timeframe: str,
        train_pct: float = 0.7,
        n_splits: int = 5,
    ) -> list[BacktestResult]:
        """
        Walk-forward validation: train on first 70%, test rolling windows.
        Returns list of out-of-sample BacktestResults.
        """
        n = len(df)
        train_size = int(n * train_pct)
        test_size = (n - train_size) // n_splits
        results = []

        for split in range(n_splits):
            start = train_size + split * test_size
            end = start + test_size
            if end > n:
                break
            test_df = df.iloc[start:end]
            result = self.run(test_df, symbol=symbol, timeframe=timeframe, warmup_bars=50)
            result.start_date = f"WF split {split + 1}"
            results.append(result)
            print(f"Walk-forward split {split+1}: return={result.total_return_pct:+.1f}%  DD={result.max_drawdown_pct:.1f}%")

        return results
