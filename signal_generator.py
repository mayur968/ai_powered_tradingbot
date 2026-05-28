"""
services/ai_engine/signal_generator.py

Trade Signal Generator — combines:
  1. SMC zone analysis (order blocks, FVGs, BOS/CHOCH)
  2. Technical indicators (RSI, MACD, EMA, VWAP, ATR)
  3. Multi-timeframe confirmation
  4. ML model confidence score (from LSTM / CNN)
  5. Volume confirmation

Outputs a TradeSignal with entry, SL, TP, R:R, and confidence.
"""

import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Optional, List
from enum import Enum

from services.smc_analysis.detector import SMCDetector, Zone, ZoneType


class SignalDirection(str, Enum):
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"


class SignalStrength(str, Enum):
    WEAK = "weak"           # < 40% confidence
    MODERATE = "moderate"   # 40–65%
    STRONG = "strong"       # 65–80%
    VERY_STRONG = "very_strong"  # > 80%


@dataclass
class TradeSignal:
    symbol: str
    direction: SignalDirection
    entry_price: float
    stop_loss: float
    take_profit_1: float          # 1:1 partial profit level
    take_profit_2: float          # 1:2 partial profit level
    take_profit_3: float          # Full target
    confidence: float             # 0.0 – 1.0
    strength: SignalStrength
    risk_reward: float
    timeframe: str

    # Evidence supporting the signal
    smc_confirmations: List[str] = field(default_factory=list)
    indicator_confirmations: List[str] = field(default_factory=list)
    volume_confirmed: bool = False
    multi_tf_confirmed: bool = False

    # Human-readable reasoning
    reasoning: str = ""

    @property
    def is_tradeable(self) -> bool:
        return (
            self.confidence >= 0.60
            and self.risk_reward >= 2.0
            and self.direction != SignalDirection.NEUTRAL
        )


class SignalGenerator:
    """
    Generates trade signals by combining multiple confirmation layers.

    Usage:
        gen = SignalGenerator()
        signal = gen.generate(
            df_primary=df_1h,
            df_higher=df_4h,
            symbol="BTCUSDT",
            timeframe="1h",
            ml_confidence=0.73,
        )
    """

    def __init__(
        self,
        min_confirmations: int = 3,
        atr_sl_multiplier: float = 1.5,  # SL = ATR * multiplier
        rr_targets: tuple = (1.0, 2.0, 3.0),  # TP levels as multiples of risk
    ):
        self.min_confirmations = min_confirmations
        self.atr_sl_multiplier = atr_sl_multiplier
        self.rr_targets = rr_targets
        self.smc = SMCDetector()

    def generate(
        self,
        df_primary: pd.DataFrame,
        symbol: str,
        timeframe: str = "1h",
        df_higher: Optional[pd.DataFrame] = None,
        ml_confidence: float = 0.5,
    ) -> TradeSignal:
        """Full signal generation pipeline."""

        # 1. Compute indicators
        indicators = self._compute_indicators(df_primary)

        # 2. SMC analysis
        smc_result = self.smc.analyze(df_primary, timeframe)
        bias = smc_result["bias"]

        # 3. Indicator signals
        ind_direction, ind_confirmations = self._indicator_signals(indicators)

        # 4. SMC confirmations
        smc_confirmations = self._smc_confirmations(smc_result, ind_direction)

        # 5. Volume confirmation
        volume_confirmed = self._volume_confirmed(df_primary, ind_direction)

        # 6. Higher timeframe alignment
        htf_confirmed = False
        if df_higher is not None:
            htf_indicators = self._compute_indicators(df_higher)
            htf_direction, _ = self._indicator_signals(htf_indicators)
            htf_confirmed = htf_direction == ind_direction

        # 7. Determine final direction
        direction = self._resolve_direction(
            bias["direction"],
            ind_direction,
            smc_confirmations,
        )

        # 8. Calculate entry, SL, TP
        current_price = df_primary["close"].iloc[-1]
        atr = indicators["atr"]
        entry, sl, tps = self._calculate_levels(
            current_price, direction, atr, smc_result["zones"]
        )

        # 9. Compute confidence score
        confirmation_count = (
            len(smc_confirmations)
            + len(ind_confirmations)
            + int(volume_confirmed)
            + int(htf_confirmed)
        )
        base_confidence = min(1.0, confirmation_count / (self.min_confirmations + 3))
        confidence = (base_confidence * 0.6) + (ml_confidence * 0.4)

        # 10. Risk/reward
        if sl == entry or entry == 0:
            rr = 0.0
        else:
            risk = abs(entry - sl)
            rr = abs(tps[2] - entry) / risk if risk > 0 else 0

        # 11. Signal strength classification
        strength = self._classify_strength(confidence)

        # 12. Build reasoning string
        reasoning = self._build_reasoning(
            direction, smc_confirmations, ind_confirmations,
            volume_confirmed, htf_confirmed, confidence
        )

        return TradeSignal(
            symbol=symbol,
            direction=direction,
            entry_price=round(entry, 6),
            stop_loss=round(sl, 6),
            take_profit_1=round(tps[0], 6),
            take_profit_2=round(tps[1], 6),
            take_profit_3=round(tps[2], 6),
            confidence=round(confidence, 3),
            strength=strength,
            risk_reward=round(rr, 2),
            timeframe=timeframe,
            smc_confirmations=smc_confirmations,
            indicator_confirmations=ind_confirmations,
            volume_confirmed=volume_confirmed,
            multi_tf_confirmed=htf_confirmed,
            reasoning=reasoning,
        )

    def _compute_indicators(self, df: pd.DataFrame) -> dict:
        close = df["close"]
        high = df["high"]
        low = df["low"]
        volume = df["volume"]

        ema20 = close.ewm(span=20).mean()
        ema50 = close.ewm(span=50).mean()
        ema200 = close.ewm(span=200).mean()

        # RSI
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))

        # MACD
        ema12 = close.ewm(span=12).mean()
        ema26 = close.ewm(span=26).mean()
        macd = ema12 - ema26
        signal = macd.ewm(span=9).mean()
        macd_hist = macd - signal

        # ATR
        tr = pd.concat([
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ], axis=1).max(axis=1)
        atr = tr.rolling(14).mean().iloc[-1]

        # VWAP (session-based approximation)
        tp = (high + low + close) / 3
        vwap = (tp * volume).cumsum() / volume.cumsum()

        # Stochastic RSI
        rsi_min = rsi.rolling(14).min()
        rsi_max = rsi.rolling(14).max()
        stoch_rsi = (rsi - rsi_min) / (rsi_max - rsi_min + 1e-10)

        # Bollinger Bands
        sma20 = close.rolling(20).mean()
        std20 = close.rolling(20).std()
        bb_upper = sma20 + 2 * std20
        bb_lower = sma20 - 2 * std20

        # ADX (simplified)
        plus_dm = high.diff().clip(lower=0)
        minus_dm = (-low.diff()).clip(lower=0)
        adx_period = 14
        plus_di = 100 * (plus_dm.rolling(adx_period).mean() / tr.rolling(adx_period).mean())
        minus_di = 100 * (minus_dm.rolling(adx_period).mean() / tr.rolling(adx_period).mean())
        dx = (abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)) * 100
        adx = dx.rolling(adx_period).mean()

        return {
            "ema20": ema20.iloc[-1], "ema50": ema50.iloc[-1], "ema200": ema200.iloc[-1],
            "rsi": rsi.iloc[-1],
            "macd": macd.iloc[-1], "macd_signal": signal.iloc[-1], "macd_hist": macd_hist.iloc[-1],
            "atr": atr,
            "vwap": vwap.iloc[-1],
            "stoch_rsi": stoch_rsi.iloc[-1],
            "bb_upper": bb_upper.iloc[-1], "bb_lower": bb_lower.iloc[-1], "bb_mid": sma20.iloc[-1],
            "adx": adx.iloc[-1],
            "close": close.iloc[-1],
            "volume": volume.iloc[-1],
            "volume_sma20": volume.rolling(20).mean().iloc[-1],
        }

    def _indicator_signals(self, ind: dict) -> tuple[SignalDirection, List[str]]:
        confirmations = []
        bullish = 0
        bearish = 0

        # EMA trend
        if ind["ema20"] > ind["ema50"] > ind["ema200"]:
            bullish += 2
            confirmations.append("EMA stack bullish (20>50>200)")
        elif ind["ema20"] < ind["ema50"] < ind["ema200"]:
            bearish += 2
            confirmations.append("EMA stack bearish (20<50<200)")

        # RSI
        if 50 < ind["rsi"] < 70:
            bullish += 1
            confirmations.append(f"RSI bullish zone ({ind['rsi']:.1f})")
        elif 30 < ind["rsi"] < 50:
            bearish += 1
            confirmations.append(f"RSI bearish zone ({ind['rsi']:.1f})")
        elif ind["rsi"] <= 30:
            bullish += 1
            confirmations.append(f"RSI oversold — potential reversal ({ind['rsi']:.1f})")
        elif ind["rsi"] >= 70:
            bearish += 1
            confirmations.append(f"RSI overbought — potential reversal ({ind['rsi']:.1f})")

        # MACD
        if ind["macd"] > ind["macd_signal"] and ind["macd_hist"] > 0:
            bullish += 1
            confirmations.append("MACD bullish crossover")
        elif ind["macd"] < ind["macd_signal"] and ind["macd_hist"] < 0:
            bearish += 1
            confirmations.append("MACD bearish crossover")

        # VWAP
        if ind["close"] > ind["vwap"]:
            bullish += 1
            confirmations.append("Price above VWAP")
        else:
            bearish += 1
            confirmations.append("Price below VWAP")

        # ADX trend strength
        if ind["adx"] > 25:
            confirmations.append(f"ADX {ind['adx']:.1f} — strong trend")

        direction = (
            SignalDirection.LONG if bullish > bearish
            else SignalDirection.SHORT if bearish > bullish
            else SignalDirection.NEUTRAL
        )
        return direction, confirmations

    def _smc_confirmations(self, smc_result: dict, direction: SignalDirection) -> List[str]:
        confirmations = []
        zones: List[Zone] = smc_result["zones"]

        for zone in zones:
            if direction == SignalDirection.LONG:
                if zone.zone_type in (ZoneType.ORDER_BLOCK_BULLISH, ZoneType.FVG_BULLISH):
                    confirmations.append(f"Bullish {zone.zone_type.value} at {zone.midpoint:.4f}")
                if zone.zone_type == ZoneType.BOS_BULLISH:
                    confirmations.append("Bullish Break of Structure confirmed")
                if zone.zone_type == ZoneType.CHOCH_BULLISH:
                    confirmations.append("Change of Character — bullish reversal signal")
            elif direction == SignalDirection.SHORT:
                if zone.zone_type in (ZoneType.ORDER_BLOCK_BEARISH, ZoneType.FVG_BEARISH):
                    confirmations.append(f"Bearish {zone.zone_type.value} at {zone.midpoint:.4f}")
                if zone.zone_type == ZoneType.BOS_BEARISH:
                    confirmations.append("Bearish Break of Structure confirmed")

        return confirmations[:5]  # Top 5 most relevant

    def _volume_confirmed(self, df: pd.DataFrame, direction: SignalDirection) -> bool:
        recent = df.tail(3)
        avg_volume = df["volume"].rolling(20).mean().iloc[-1]
        recent_avg = recent["volume"].mean()
        if recent_avg < avg_volume * 1.2:
            return False
        if direction == SignalDirection.LONG:
            return (recent["close"] > recent["open"]).sum() >= 2
        else:
            return (recent["close"] < recent["open"]).sum() >= 2

    def _resolve_direction(
        self,
        bias_direction: str,
        ind_direction: SignalDirection,
        smc_confirmations: List[str],
    ) -> SignalDirection:
        if bias_direction == "bullish" and ind_direction == SignalDirection.LONG:
            return SignalDirection.LONG
        if bias_direction == "bearish" and ind_direction == SignalDirection.SHORT:
            return SignalDirection.SHORT
        if len(smc_confirmations) >= 2:
            return ind_direction
        return SignalDirection.NEUTRAL

    def _calculate_levels(
        self,
        price: float,
        direction: SignalDirection,
        atr: float,
        zones: List[Zone],
    ) -> tuple:
        sl_distance = atr * self.atr_sl_multiplier

        if direction == SignalDirection.LONG:
            entry = price
            sl = price - sl_distance
            tps = [
                price + sl_distance * self.rr_targets[0],
                price + sl_distance * self.rr_targets[1],
                price + sl_distance * self.rr_targets[2],
            ]
        elif direction == SignalDirection.SHORT:
            entry = price
            sl = price + sl_distance
            tps = [
                price - sl_distance * self.rr_targets[0],
                price - sl_distance * self.rr_targets[1],
                price - sl_distance * self.rr_targets[2],
            ]
        else:
            entry = price
            sl = price - sl_distance
            tps = [price, price, price]

        return entry, sl, tps

    def _classify_strength(self, confidence: float) -> SignalStrength:
        if confidence >= 0.80:
            return SignalStrength.VERY_STRONG
        if confidence >= 0.65:
            return SignalStrength.STRONG
        if confidence >= 0.40:
            return SignalStrength.MODERATE
        return SignalStrength.WEAK

    def _build_reasoning(
        self, direction, smc_conf, ind_conf, vol, htf, confidence
    ) -> str:
        lines = [f"Direction: {direction.value.upper()} | Confidence: {confidence:.0%}"]
        if smc_conf:
            lines.append("SMC: " + " · ".join(smc_conf[:2]))
        if ind_conf:
            lines.append("Indicators: " + " · ".join(ind_conf[:2]))
        if vol:
            lines.append("Volume confirms the move")
        if htf:
            lines.append("Higher timeframe aligned")
        return " | ".join(lines)
