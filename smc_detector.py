"""
services/smc_analysis/detector.py

Smart Money Concepts (SMC) detection engine.
All detection runs on OHLCV DataFrames and returns structured zone objects
that the frontend overlays directly on the chart.

Concepts implemented:
  - Fair Value Gaps (FVG)
  - Order Blocks (OB)
  - Breaker Blocks
  - Break of Structure (BOS)
  - Change of Character (CHOCH)
  - Liquidity zones (equal highs / equal lows)
  - Support & Resistance (dynamic)
  - Supply & Demand zones
"""

import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from typing import Literal, List, Optional
from enum import Enum


class ZoneType(str, Enum):
    FVG_BULLISH = "fvg_bullish"
    FVG_BEARISH = "fvg_bearish"
    ORDER_BLOCK_BULLISH = "ob_bullish"
    ORDER_BLOCK_BEARISH = "ob_bearish"
    BREAKER_BULLISH = "breaker_bullish"
    BREAKER_BEARISH = "breaker_bearish"
    BOS_BULLISH = "bos_bullish"
    BOS_BEARISH = "bos_bearish"
    CHOCH_BULLISH = "choch_bullish"
    CHOCH_BEARISH = "choch_bearish"
    LIQUIDITY_HIGH = "liquidity_high"
    LIQUIDITY_LOW = "liquidity_low"
    SUPPORT = "support"
    RESISTANCE = "resistance"
    SUPPLY = "supply"
    DEMAND = "demand"


@dataclass
class Zone:
    zone_type: ZoneType
    top: float                      # Upper price of zone
    bottom: float                   # Lower price of zone
    start_index: int                # Bar index where zone begins
    end_index: Optional[int]        # None = zone is still active
    timeframe: str = "1h"
    strength: float = 1.0           # 0–1 confidence score
    mitigated: bool = False         # Has price entered the zone?
    tags: List[str] = field(default_factory=list)

    @property
    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def size(self) -> float:
        return self.top - self.bottom


class SMCDetector:
    """
    Detects Smart Money Concepts on OHLCV data.

    Usage:
        detector = SMCDetector(swing_length=5, fvg_min_gap_pct=0.05)
        df = pd.DataFrame(...)  # columns: open, high, low, close, volume
        analysis = detector.analyze(df, timeframe="1h")
    """

    def __init__(
        self,
        swing_length: int = 5,          # Bars each side for swing hi/lo
        fvg_min_gap_pct: float = 0.05,  # Min FVG gap as % of price
        ob_lookback: int = 10,          # Bars to look back for order blocks
        liquidity_tolerance_pct: float = 0.02,  # % tolerance for equal H/L
    ):
        self.swing_length = swing_length
        self.fvg_min_gap_pct = fvg_min_gap_pct
        self.ob_lookback = ob_lookback
        self.liquidity_tolerance = liquidity_tolerance_pct / 100

    # ── Main entry point ──────────────────────────────────────────────────

    def analyze(self, df: pd.DataFrame, timeframe: str = "1h") -> dict:
        """Run full SMC analysis. Returns all detected zones."""
        df = self._validate_and_prepare(df)

        zones: List[Zone] = []
        zones.extend(self.detect_fvg(df, timeframe))
        zones.extend(self.detect_order_blocks(df, timeframe))
        zones.extend(self.detect_bos_choch(df, timeframe))
        zones.extend(self.detect_liquidity_zones(df, timeframe))
        zones.extend(self.detect_supply_demand(df, timeframe))

        # Mark mitigated zones (price has returned to the zone)
        current_price = df["close"].iloc[-1]
        for z in zones:
            if z.bottom <= current_price <= z.top:
                z.mitigated = True

        return {
            "zones": zones,
            "swing_highs": self._get_swing_highs(df).tolist(),
            "swing_lows": self._get_swing_lows(df).tolist(),
            "current_structure": self._get_market_structure(df),
            "bias": self._get_bias(df),
        }

    # ── Fair Value Gaps ───────────────────────────────────────────────────

    def detect_fvg(self, df: pd.DataFrame, timeframe: str = "1h") -> List[Zone]:
        """
        FVG = gap between candle[i-2].high and candle[i].low (bullish)
               or between candle[i-2].low and candle[i].high (bearish).
        Gap must exceed fvg_min_gap_pct threshold.
        """
        zones = []
        min_gap_size = df["close"].mean() * self.fvg_min_gap_pct / 100

        for i in range(2, len(df)):
            prev_prev = df.iloc[i - 2]
            curr = df.iloc[i]

            # Bullish FVG: current low > prev_prev high
            gap_top = curr["low"]
            gap_bottom = prev_prev["high"]
            if gap_top > gap_bottom and (gap_top - gap_bottom) >= min_gap_size:
                zones.append(Zone(
                    zone_type=ZoneType.FVG_BULLISH,
                    top=gap_top,
                    bottom=gap_bottom,
                    start_index=i - 2,
                    end_index=None,
                    timeframe=timeframe,
                    strength=min(1.0, (gap_top - gap_bottom) / (gap_bottom * 0.005)),
                ))

            # Bearish FVG: current high < prev_prev low
            gap_top = prev_prev["low"]
            gap_bottom = curr["high"]
            if gap_top > gap_bottom and (gap_top - gap_bottom) >= min_gap_size:
                zones.append(Zone(
                    zone_type=ZoneType.FVG_BEARISH,
                    top=gap_top,
                    bottom=gap_bottom,
                    start_index=i - 2,
                    end_index=None,
                    timeframe=timeframe,
                    strength=min(1.0, (gap_top - gap_bottom) / (gap_top * 0.005)),
                ))

        return zones

    # ── Order Blocks ──────────────────────────────────────────────────────

    def detect_order_blocks(self, df: pd.DataFrame, timeframe: str = "1h") -> List[Zone]:
        """
        Order Block = last bearish candle before a bullish impulse (bullish OB)
                    = last bullish candle before a bearish impulse (bearish OB).
        Impulse = 3 consecutive candles in one direction with increasing volume.
        """
        zones = []
        impulse_bars = 3

        for i in range(impulse_bars + 1, len(df)):
            window = df.iloc[i - impulse_bars: i]

            # Bullish impulse (all up closes, rising volume)
            if all(window["close"] > window["open"]) and window["volume"].is_monotonic_increasing:
                # Look for last bearish candle before this impulse
                ob_bar = df.iloc[i - impulse_bars - 1]
                if ob_bar["close"] < ob_bar["open"]:  # bearish candle = bullish OB
                    zones.append(Zone(
                        zone_type=ZoneType.ORDER_BLOCK_BULLISH,
                        top=ob_bar["open"],
                        bottom=ob_bar["low"],
                        start_index=i - impulse_bars - 1,
                        end_index=None,
                        timeframe=timeframe,
                        strength=self._ob_strength(window),
                    ))

            # Bearish impulse (all down closes, rising volume)
            if all(window["close"] < window["open"]) and window["volume"].is_monotonic_increasing:
                ob_bar = df.iloc[i - impulse_bars - 1]
                if ob_bar["close"] > ob_bar["open"]:  # bullish candle = bearish OB
                    zones.append(Zone(
                        zone_type=ZoneType.ORDER_BLOCK_BEARISH,
                        top=ob_bar["high"],
                        bottom=ob_bar["close"],
                        start_index=i - impulse_bars - 1,
                        end_index=None,
                        timeframe=timeframe,
                        strength=self._ob_strength(window),
                    ))

        return zones

    # ── BOS / CHOCH ───────────────────────────────────────────────────────

    def detect_bos_choch(self, df: pd.DataFrame, timeframe: str = "1h") -> List[Zone]:
        """
        BOS  = Break of Structure — continuation signal.
        CHOCH = Change of Character — reversal signal.
        Both detected by comparing current close to previous swing high/low.
        CHOCH occurs when structure breaks against the prevailing trend.
        """
        zones = []
        swing_highs = self._get_swing_highs(df)
        swing_lows = self._get_swing_lows(df)

        # Determine prevailing trend from first half of data
        trend = "bullish" if df["close"].iloc[-1] > df["close"].iloc[len(df) // 2] else "bearish"

        for i in range(self.swing_length + 1, len(df)):
            close = df["close"].iloc[i]
            prev_swing_high = swing_highs.iloc[:i].dropna().iloc[-1] if not swing_highs.iloc[:i].dropna().empty else None
            prev_swing_low = swing_lows.iloc[:i].dropna().iloc[-1] if not swing_lows.iloc[:i].dropna().empty else None

            if prev_swing_high is not None and close > prev_swing_high:
                zone_type = ZoneType.BOS_BULLISH if trend == "bullish" else ZoneType.CHOCH_BULLISH
                zones.append(Zone(
                    zone_type=zone_type,
                    top=close,
                    bottom=prev_swing_high,
                    start_index=i,
                    end_index=i,
                    timeframe=timeframe,
                    strength=0.8 if zone_type == ZoneType.BOS_BULLISH else 1.0,
                    tags=["reversal"] if "choch" in zone_type.value else ["continuation"],
                ))

            if prev_swing_low is not None and close < prev_swing_low:
                zone_type = ZoneType.BOS_BEARISH if trend == "bearish" else ZoneType.CHOCH_BEARISH
                zones.append(Zone(
                    zone_type=zone_type,
                    top=prev_swing_low,
                    bottom=close,
                    start_index=i,
                    end_index=i,
                    timeframe=timeframe,
                    strength=0.8 if zone_type == ZoneType.BOS_BEARISH else 1.0,
                    tags=["reversal"] if "choch" in zone_type.value else ["continuation"],
                ))

        return zones

    # ── Liquidity Zones ───────────────────────────────────────────────────

    def detect_liquidity_zones(self, df: pd.DataFrame, timeframe: str = "1h") -> List[Zone]:
        """
        Liquidity = clusters of equal highs or equal lows (stop-hunt targets).
        Two swing points are "equal" if within liquidity_tolerance of each other.
        """
        zones = []
        swing_highs = self._get_swing_highs(df).dropna()
        swing_lows = self._get_swing_lows(df).dropna()

        def find_clusters(series: pd.Series, zone_type: ZoneType) -> List[Zone]:
            result = []
            values = series.values
            indices = series.index.tolist()
            used = set()
            for i in range(len(values)):
                if i in used:
                    continue
                cluster = [i]
                for j in range(i + 1, len(values)):
                    if abs(values[i] - values[j]) / values[i] <= self.liquidity_tolerance:
                        cluster.append(j)
                        used.add(j)
                if len(cluster) >= 2:
                    avg_price = np.mean([values[k] for k in cluster])
                    result.append(Zone(
                        zone_type=zone_type,
                        top=avg_price * (1 + self.liquidity_tolerance),
                        bottom=avg_price * (1 - self.liquidity_tolerance),
                        start_index=indices[cluster[0]],
                        end_index=None,
                        timeframe=timeframe,
                        strength=min(1.0, len(cluster) * 0.25),
                        tags=["stop_hunt_target"],
                    ))
            return result

        zones.extend(find_clusters(swing_highs, ZoneType.LIQUIDITY_HIGH))
        zones.extend(find_clusters(swing_lows, ZoneType.LIQUIDITY_LOW))
        return zones

    # ── Supply & Demand ───────────────────────────────────────────────────

    def detect_supply_demand(self, df: pd.DataFrame, timeframe: str = "1h") -> List[Zone]:
        """
        Supply zone = consolidation followed by a strong bearish move.
        Demand zone = consolidation followed by a strong bullish move.
        Consolidation = ATR < 30% of 20-period average ATR.
        """
        zones = []
        atr = self._compute_atr(df, period=14)
        avg_atr = atr.rolling(20).mean()

        for i in range(20, len(df) - 3):
            is_consolidation = atr.iloc[i] < avg_atr.iloc[i] * 0.3
            if not is_consolidation:
                continue

            consol_high = df["high"].iloc[max(0, i - 5): i + 1].max()
            consol_low = df["low"].iloc[max(0, i - 5): i + 1].min()

            # Demand: consolidation followed by bullish expansion
            if (df["close"].iloc[i + 1] - df["open"].iloc[i + 1]) > atr.iloc[i] * 1.5:
                zones.append(Zone(
                    zone_type=ZoneType.DEMAND,
                    top=consol_high,
                    bottom=consol_low,
                    start_index=max(0, i - 5),
                    end_index=None,
                    timeframe=timeframe,
                    strength=0.75,
                    tags=["institutional_demand"],
                ))

            # Supply: consolidation followed by bearish expansion
            if (df["open"].iloc[i + 1] - df["close"].iloc[i + 1]) > atr.iloc[i] * 1.5:
                zones.append(Zone(
                    zone_type=ZoneType.SUPPLY,
                    top=consol_high,
                    bottom=consol_low,
                    start_index=max(0, i - 5),
                    end_index=None,
                    timeframe=timeframe,
                    strength=0.75,
                    tags=["institutional_supply"],
                ))

        return zones

    # ── Helpers ───────────────────────────────────────────────────────────

    def _validate_and_prepare(self, df: pd.DataFrame) -> pd.DataFrame:
        required = {"open", "high", "low", "close", "volume"}
        missing = required - set(df.columns)
        if missing:
            raise ValueError(f"DataFrame missing columns: {missing}")
        df = df.copy().reset_index(drop=True)
        df[["open", "high", "low", "close", "volume"]] = df[
            ["open", "high", "low", "close", "volume"]
        ].astype(float)
        return df

    def _get_swing_highs(self, df: pd.DataFrame) -> pd.Series:
        highs = df["high"]
        swing = pd.Series(np.nan, index=highs.index)
        n = self.swing_length
        for i in range(n, len(highs) - n):
            window = highs.iloc[i - n: i + n + 1]
            if highs.iloc[i] == window.max():
                swing.iloc[i] = highs.iloc[i]
        return swing

    def _get_swing_lows(self, df: pd.DataFrame) -> pd.Series:
        lows = df["low"]
        swing = pd.Series(np.nan, index=lows.index)
        n = self.swing_length
        for i in range(n, len(lows) - n):
            window = lows.iloc[i - n: i + n + 1]
            if lows.iloc[i] == window.min():
                swing.iloc[i] = lows.iloc[i]
        return swing

    def _ob_strength(self, impulse_window: pd.DataFrame) -> float:
        """Score an order block by the size of the impulse it caused."""
        move = abs(impulse_window["close"].iloc[-1] - impulse_window["open"].iloc[0])
        avg_range = (impulse_window["high"] - impulse_window["low"]).mean()
        return min(1.0, move / (avg_range * 3))

    def _compute_atr(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        return true_range.rolling(period).mean()

    def _get_market_structure(self, df: pd.DataFrame) -> str:
        swing_highs = self._get_swing_highs(df).dropna()
        swing_lows = self._get_swing_lows(df).dropna()
        if len(swing_highs) < 2 or len(swing_lows) < 2:
            return "undetermined"
        higher_highs = swing_highs.iloc[-1] > swing_highs.iloc[-2]
        higher_lows = swing_lows.iloc[-1] > swing_lows.iloc[-2]
        if higher_highs and higher_lows:
            return "bullish"
        if not higher_highs and not higher_lows:
            return "bearish"
        return "ranging"

    def _get_bias(self, df: pd.DataFrame) -> dict:
        structure = self._get_market_structure(df)
        ema_20 = df["close"].ewm(span=20).mean()
        ema_50 = df["close"].ewm(span=50).mean()
        price_above_ema20 = df["close"].iloc[-1] > ema_20.iloc[-1]
        ema_bullish = ema_20.iloc[-1] > ema_50.iloc[-1]

        bullish_signals = sum([
            structure == "bullish",
            price_above_ema20,
            ema_bullish,
        ])
        return {
            "direction": "bullish" if bullish_signals >= 2 else "bearish",
            "strength": round(bullish_signals / 3, 2),
            "structure": structure,
        }
