"""
services/risk_engine/manager.py

Smart Risk Management Engine.
Enforces capital preservation rules before any order reaches execution.

Principles:
  - Position size based on defined risk % per trade (not gut feel)
  - Hard daily loss limit — kill switch triggers automatically
  - Drawdown protection — reduces size during losing streaks
  - R:R validation — rejects setups below minimum reward ratio
  - Paper trading firewall — live trading requires explicit unlock
"""

from dataclasses import dataclass
from typing import Optional
from enum import Enum
import math

from core.config import settings


class RejectionReason(str, Enum):
    DAILY_LOSS_LIMIT = "daily_loss_limit_hit"
    EMERGENCY_STOP = "emergency_stop_active"
    INSUFFICIENT_RR = "risk_reward_below_minimum"
    POSITION_TOO_LARGE = "position_size_exceeds_limit"
    MAX_OPEN_TRADES = "max_open_trades_reached"
    PAPER_MODE = "paper_trading_only"
    LOW_CONFIDENCE = "signal_confidence_too_low"


@dataclass
class RiskAssessment:
    approved: bool
    position_size_usd: float        # Dollar amount to risk
    position_size_units: float      # Units of the asset
    stop_loss_price: float
    take_profit_price: float
    risk_amount_usd: float          # Max loss on this trade
    reward_amount_usd: float        # Max gain on this trade
    risk_reward_ratio: float
    risk_pct_of_account: float      # % of account at risk
    drawdown_adjustment: float      # Multiplier applied (0.25–1.0)
    rejection_reason: Optional[RejectionReason] = None
    warnings: list[str] = None

    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


class RiskManager:
    """
    Usage:
        rm = RiskManager(account_balance=10000)
        assessment = rm.assess_trade(
            signal_price=45000,
            stop_loss=44000,
            take_profit=47000,
            confidence=0.78,
            account_balance=10000,
            daily_pnl=-200,
            open_trades=2,
        )
        if assessment.approved:
            execute_order(size=assessment.position_size_units)
    """

    def __init__(
        self,
        risk_pct: float = None,              # % of account to risk per trade
        max_daily_loss_pct: float = None,    # Daily kill switch %
        min_risk_reward: float = 2.0,        # Minimum R:R ratio
        max_open_trades: int = 5,
        min_signal_confidence: float = 0.60,
    ):
        self.risk_pct = risk_pct or settings.MAX_ACCOUNT_RISK_PCT
        self.max_daily_loss_pct = max_daily_loss_pct or settings.MAX_DAILY_LOSS_PCT
        self.min_risk_reward = min_risk_reward
        self.max_open_trades = max_open_trades
        self.min_signal_confidence = min_signal_confidence

    def assess_trade(
        self,
        signal_price: float,
        stop_loss: float,
        take_profit: float,
        confidence: float,
        account_balance: float,
        daily_pnl: float = 0.0,
        open_trades: int = 0,
        is_live: bool = False,
    ) -> RiskAssessment:
        """
        Full risk assessment for a proposed trade.
        Returns an approved or rejected RiskAssessment.
        """
        # ── Hard stops first ─────────────────────────────────────────────

        if settings.EMERGENCY_STOP:
            return self._reject(RejectionReason.EMERGENCY_STOP, signal_price, stop_loss, take_profit, account_balance)

        if is_live and not settings.live_trading_allowed:
            return self._reject(RejectionReason.PAPER_MODE, signal_price, stop_loss, take_profit, account_balance)

        daily_loss_pct = abs(min(0, daily_pnl)) / account_balance * 100
        if daily_loss_pct >= self.max_daily_loss_pct:
            return self._reject(RejectionReason.DAILY_LOSS_LIMIT, signal_price, stop_loss, take_profit, account_balance)

        if open_trades >= self.max_open_trades:
            return self._reject(RejectionReason.MAX_OPEN_TRADES, signal_price, stop_loss, take_profit, account_balance)

        if confidence < self.min_signal_confidence:
            return self._reject(RejectionReason.LOW_CONFIDENCE, signal_price, stop_loss, take_profit, account_balance)

        # ── Compute risk metrics ──────────────────────────────────────────

        stop_distance = abs(signal_price - stop_loss)
        reward_distance = abs(take_profit - signal_price)

        if stop_distance == 0:
            return self._reject(RejectionReason.INSUFFICIENT_RR, signal_price, stop_loss, take_profit, account_balance)

        rr_ratio = reward_distance / stop_distance

        if rr_ratio < self.min_risk_reward:
            return self._reject(RejectionReason.INSUFFICIENT_RR, signal_price, stop_loss, take_profit, account_balance)

        # ── Drawdown-adjusted position sizing ────────────────────────────

        drawdown_adj = self._drawdown_multiplier(daily_pnl, account_balance)
        adjusted_risk_pct = self.risk_pct * drawdown_adj

        risk_amount = account_balance * (adjusted_risk_pct / 100)
        position_size_units = risk_amount / stop_distance
        position_size_usd = position_size_units * signal_price

        # Sanity check — max 20% of account in one position
        max_position_usd = account_balance * 0.20
        if position_size_usd > max_position_usd:
            position_size_usd = max_position_usd
            position_size_units = position_size_usd / signal_price
            risk_amount = position_size_units * stop_distance

        actual_risk_pct = (risk_amount / account_balance) * 100

        warnings = []
        if drawdown_adj < 1.0:
            warnings.append(f"Position reduced to {drawdown_adj*100:.0f}% due to drawdown protection")
        if actual_risk_pct > 1.5:
            warnings.append(f"Risk {actual_risk_pct:.1f}% is elevated — consider tighter stop")

        return RiskAssessment(
            approved=True,
            position_size_usd=round(position_size_usd, 2),
            position_size_units=round(position_size_units, 6),
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            risk_amount_usd=round(risk_amount, 2),
            reward_amount_usd=round(position_size_units * reward_distance, 2),
            risk_reward_ratio=round(rr_ratio, 2),
            risk_pct_of_account=round(actual_risk_pct, 2),
            drawdown_adjustment=drawdown_adj,
            warnings=warnings,
        )

    def _drawdown_multiplier(self, daily_pnl: float, account_balance: float) -> float:
        """
        Reduce position size during losing streaks.
        At 0% drawdown → full size (1.0)
        At 2.5% drawdown → half size (0.5)
        At 5% drawdown → quarter size (0.25)
        """
        drawdown_pct = abs(min(0, daily_pnl)) / account_balance * 100
        limit = self.max_daily_loss_pct

        if drawdown_pct <= 0:
            return 1.0
        if drawdown_pct >= limit * 0.5:
            return 0.25
        if drawdown_pct >= limit * 0.25:
            return 0.5
        return 1.0 - (drawdown_pct / limit * 0.5)

    def _reject(
        self,
        reason: RejectionReason,
        signal_price: float,
        stop_loss: float,
        take_profit: float,
        account_balance: float,
    ) -> RiskAssessment:
        stop_distance = abs(signal_price - stop_loss) or 1
        reward_distance = abs(take_profit - signal_price)
        return RiskAssessment(
            approved=False,
            position_size_usd=0,
            position_size_units=0,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            risk_amount_usd=0,
            reward_amount_usd=0,
            risk_reward_ratio=round(reward_distance / stop_distance, 2),
            risk_pct_of_account=0,
            drawdown_adjustment=0,
            rejection_reason=reason,
        )

    def kelly_criterion(
        self,
        win_rate: float,           # Historical win rate 0–1
        avg_win_pct: float,        # Average winning trade %
        avg_loss_pct: float,       # Average losing trade %
    ) -> float:
        """
        Full Kelly position size as % of account.
        Halved (half-Kelly) for safety — full Kelly is extremely aggressive.
        """
        if avg_loss_pct <= 0:
            return 0.0
        b = avg_win_pct / avg_loss_pct  # Win/loss ratio
        p = win_rate
        q = 1 - win_rate
        kelly = (b * p - q) / b
        half_kelly = max(0.0, kelly / 2)  # Never go negative
        return min(half_kelly, self.risk_pct / 100)  # Cap at user's risk setting
