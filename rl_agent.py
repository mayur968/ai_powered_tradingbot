"""
ai_models/rl_agent/agent.py

Reinforcement Learning trading agent using Stable-Baselines3 (PPO).
The agent learns to allocate capital optimally given market state observations.

State space (observation):
  - Last N candle OHLCV (normalised)
  - Technical indicator values (RSI, MACD, ATR, BB position)
  - SMC zone proximity (distance to nearest OB, FVG)
  - Current position state (long/short/flat, unrealised P&L)
  - Account metrics (daily P&L %, drawdown %)
  - Sentiment score

Action space (discrete):
  0 = Hold / do nothing
  1 = Open long (risk 1% of account)
  2 = Open short (risk 1% of account)
  3 = Close position
  4 = Add to long (scale in)
  5 = Reduce position (scale out 50%)

Reward function:
  - Primary: risk-adjusted P&L (Sharpe-like)
  - Penalty: drawdown, excessive trading, holding losing positions too long
  - Bonus: clean entries from SMC zones, high R:R trades

Training:
  python -m ai_models.rl_agent.train \
      --timesteps 1_000_000 \
      --symbol BTCUSDT \
      --timeframe 1h
"""

import numpy as np
import pandas as pd
from dataclasses import dataclass
from typing import Optional, Any
import math

try:
    import gymnasium as gym
    from gymnasium import spaces
    GYM_AVAILABLE = True
except ImportError:
    try:
        import gym
        from gym import spaces
        GYM_AVAILABLE = True
    except ImportError:
        GYM_AVAILABLE = False

try:
    from stable_baselines3 import PPO, A2C
    from stable_baselines3.common.env_checker import check_env
    from stable_baselines3.common.callbacks import EvalCallback, StopTrainingOnRewardThreshold
    from stable_baselines3.common.monitor import Monitor
    SB3_AVAILABLE = True
except ImportError:
    SB3_AVAILABLE = False


# ── Environment ───────────────────────────────────────────────────────────────

class TradingEnv(gym.Env if GYM_AVAILABLE else object):
    """
    Custom Gymnasium environment for the RL trading agent.

    The environment replays historical data and lets the agent take actions
    at each bar. Rewards are shaped to encourage profitable, low-drawdown trading.

    Example:
        env = TradingEnv(df, initial_capital=10000)
        obs, info = env.reset()
        while True:
            action = model.predict(obs)[0]
            obs, reward, done, truncated, info = env.step(action)
            if done or truncated:
                break
    """

    metadata = {"render_modes": ["human"]}

    N_DISCRETE_ACTIONS = 6
    LOOKBACK = 50           # Candles in observation window
    N_INDICATOR_FEATURES = 10
    N_POSITION_FEATURES = 5
    N_OBS_FEATURES = LOOKBACK * 5 + N_INDICATOR_FEATURES + N_POSITION_FEATURES

    # Reward shaping weights
    REWARD_TRADE_COST = -0.0003       # Cost per trade (commission proxy)
    REWARD_HOLD_LOSS = -0.0001        # Penalty per bar holding a losing position
    REWARD_DRAWDOWN_PENALTY = -2.0    # Multiplier for drawdown penalty
    REWARD_WIN_BONUS = 0.5            # Bonus for clean profitable close

    def __init__(
        self,
        df: pd.DataFrame,
        initial_capital: float = 10_000.0,
        risk_pct: float = 1.5,
        commission_bps: float = 5,
        max_hold_bars: int = 200,
    ):
        super().__init__()
        self.df = df.reset_index(drop=True)
        self.n = len(df)
        self.initial_capital = initial_capital
        self.risk_pct = risk_pct
        self.commission_bps = commission_bps
        self.max_hold_bars = max_hold_bars

        # Gymnasium spaces
        if GYM_AVAILABLE:
            self.action_space = spaces.Discrete(self.N_DISCRETE_ACTIONS)
            self.observation_space = spaces.Box(
                low=-10.0, high=10.0,
                shape=(self.N_OBS_FEATURES,),
                dtype=np.float32
            )

        self._reset_state()

    def reset(self, seed=None, options=None):
        super().reset(seed=seed) if GYM_AVAILABLE else None
        self._reset_state()
        obs = self._get_obs()
        return obs, {}

    def step(self, action: int):
        assert 0 <= action < self.N_DISCRETE_ACTIONS

        price = float(self.df["close"].iloc[self.current_bar])
        reward = 0.0
        info = {}

        # ── Execute action ─────────────────────────────────────────────────
        if action == 0:  # Hold
            pass

        elif action == 1 and self.position == 0:  # Open long
            risk_cap = self.equity * (self.risk_pct / 100)
            self.position = 1
            self.entry_price = price
            self.position_size = risk_cap / (price * 0.02)  # ATR proxy
            self.hold_bars = 0
            cost = price * self.position_size * (self.commission_bps / 10000)
            self.equity -= cost
            reward += self.REWARD_TRADE_COST

        elif action == 2 and self.position == 0:  # Open short
            risk_cap = self.equity * (self.risk_pct / 100)
            self.position = -1
            self.entry_price = price
            self.position_size = risk_cap / (price * 0.02)
            self.hold_bars = 0
            cost = price * self.position_size * (self.commission_bps / 10000)
            self.equity -= cost
            reward += self.REWARD_TRADE_COST

        elif action == 3 and self.position != 0:  # Close position
            pnl = self._close_position(price)
            reward += pnl / self.equity * 10  # Normalise reward
            if pnl > 0:
                reward += self.REWARD_WIN_BONUS
            info["trade_pnl"] = pnl

        elif action == 4 and self.position == 1:  # Add to long
            additional = self.position_size * 0.5
            cost = price * additional * (self.commission_bps / 10000)
            self.position_size += additional
            self.equity -= cost

        elif action == 5 and self.position != 0:  # Scale out
            scale_qty = self.position_size * 0.5
            if self.position == 1:
                partial_pnl = (price - self.entry_price) * scale_qty
            else:
                partial_pnl = (self.entry_price - price) * scale_qty
            self.position_size -= scale_qty
            self.equity += partial_pnl
            reward += partial_pnl / self.equity * 5

        # ── Unrealised P&L ─────────────────────────────────────────────────
        if self.position != 0:
            unrealised = (
                (price - self.entry_price) * self.position_size
                if self.position == 1
                else (self.entry_price - price) * self.position_size
            )
            self.hold_bars += 1

            # Penalty for holding a losing position too long
            if unrealised < 0:
                reward += self.REWARD_HOLD_LOSS * abs(unrealised / self.equity)

            # Force close after max hold bars (prevent infinite holds)
            if self.hold_bars >= self.max_hold_bars:
                pnl = self._close_position(price)
                reward += pnl / self.equity * 5

        # ── Drawdown penalty ────────────────────────────────────────────────
        current_equity = self.equity
        if self.position != 0:
            if self.position == 1:
                current_equity += (price - self.entry_price) * self.position_size
            else:
                current_equity += (self.entry_price - price) * self.position_size

        self.peak_equity = max(self.peak_equity, current_equity)
        drawdown = (self.peak_equity - current_equity) / self.peak_equity
        if drawdown > 0.05:
            reward += self.REWARD_DRAWDOWN_PENALTY * drawdown

        # ── Advance bar ─────────────────────────────────────────────────────
        self.current_bar += 1
        done = self.current_bar >= self.n - 1
        truncated = current_equity <= self.initial_capital * 0.5  # Ruin condition

        self.equity_curve.append(current_equity)
        obs = self._get_obs() if not done else np.zeros(self.N_OBS_FEATURES, dtype=np.float32)

        return obs, float(reward), done, truncated, info

    def _close_position(self, price: float) -> float:
        if self.position == 1:
            pnl = (price - self.entry_price) * self.position_size
        else:
            pnl = (self.entry_price - price) * self.position_size
        cost = price * self.position_size * (self.commission_bps / 10000)
        net = pnl - cost
        self.equity += net
        self.position = 0
        self.position_size = 0.0
        self.entry_price = 0.0
        self.hold_bars = 0
        self.total_trades += 1
        if net > 0:
            self.wins += 1
        return net

    def _get_obs(self) -> np.ndarray:
        start = max(0, self.current_bar - self.LOOKBACK)
        window = self.df.iloc[start:self.current_bar + 1]

        if len(window) < 2:
            return np.zeros(self.N_OBS_FEATURES, dtype=np.float32)

        close = window["close"].values.astype(float)
        o = window["open"].values.astype(float)
        h = window["high"].values.astype(float)
        l = window["low"].values.astype(float)
        v = window["volume"].values.astype(float)

        # Normalise OHLCV
        price_std = close.std() + 1e-8
        norm_close = (close - close.mean()) / price_std
        norm_open = (o - close.mean()) / price_std
        norm_high = (h - close.mean()) / price_std
        norm_low = (l - close.mean()) / price_std
        vol_std = v.std() + 1e-8
        norm_vol = (v - v.mean()) / vol_std

        # Pad if shorter than LOOKBACK
        def pad(arr):
            if len(arr) < self.LOOKBACK:
                return np.pad(arr, (self.LOOKBACK - len(arr), 0))
            return arr[-self.LOOKBACK:]

        ohlcv_features = np.concatenate([
            pad(norm_close), pad(norm_open),
            pad(norm_high), pad(norm_low), pad(norm_vol)
        ])

        # Quick indicator features (no TA-Lib dependency)
        last_close = float(close[-1])
        ema20 = float(pd.Series(close).ewm(span=20).mean().iloc[-1])
        ema50 = float(pd.Series(close).ewm(span=50).mean().iloc[-1])
        delta = np.diff(close)
        gain = np.maximum(delta, 0).mean()
        loss = np.maximum(-delta, 0).mean()
        rsi = 100 - 100 / (1 + gain / (loss + 1e-10))
        tr = h - l
        atr = tr[-14:].mean() if len(tr) >= 14 else tr.mean()

        indicator_features = np.array([
            (last_close - ema20) / (atr + 1e-8),
            (last_close - ema50) / (atr + 1e-8),
            (rsi - 50) / 50,
            atr / last_close,
            np.sign(close[-1] - close[-2]) if len(close) >= 2 else 0,
            norm_vol[-1],
            (h[-1] - l[-1]) / (atr + 1e-8),
            (close[-1] - o[-1]) / (atr + 1e-8),
            min(len(window) / self.LOOKBACK, 1.0),
            float(self.current_bar) / self.n,
        ], dtype=np.float32)

        # Position features
        position_features = np.array([
            float(self.position),
            (last_close - self.entry_price) / (atr + 1e-8) if self.position != 0 else 0,
            float(self.hold_bars) / self.max_hold_bars,
            (self.equity - self.initial_capital) / self.initial_capital,
            (self.peak_equity - self.equity) / self.peak_equity if self.peak_equity > 0 else 0,
        ], dtype=np.float32)

        obs = np.concatenate([ohlcv_features, indicator_features, position_features])
        obs = np.clip(np.nan_to_num(obs, 0.0), -10.0, 10.0).astype(np.float32)
        return obs

    def _reset_state(self):
        self.current_bar = self.LOOKBACK
        self.equity = self.initial_capital
        self.peak_equity = self.initial_capital
        self.position = 0          # 0=flat, 1=long, -1=short
        self.entry_price = 0.0
        self.position_size = 0.0
        self.hold_bars = 0
        self.total_trades = 0
        self.wins = 0
        self.equity_curve = [self.initial_capital]

    @property
    def win_rate(self) -> float:
        return self.wins / self.total_trades if self.total_trades > 0 else 0.0


# ── Training helper ───────────────────────────────────────────────────────────

def train_agent(
    df: pd.DataFrame,
    output_path: str = "ai_models/rl_agent/best_agent.zip",
    timesteps: int = 500_000,
    algorithm: str = "PPO",
) -> Any:
    """
    Train the RL agent on historical data.

    Args:
        df: OHLCV DataFrame
        output_path: Where to save the trained model
        timesteps: Training steps (500k ≈ 2–3 hours on CPU)
        algorithm: "PPO" (default) or "A2C"

    Returns:
        Trained model
    """
    if not (GYM_AVAILABLE and SB3_AVAILABLE):
        raise ImportError(
            "Install training dependencies: pip install gymnasium stable-baselines3"
        )

    # Train/eval split
    split = int(len(df) * 0.8)
    train_df = df.iloc[:split]
    eval_df = df.iloc[split:]

    train_env = Monitor(TradingEnv(train_df))
    eval_env = Monitor(TradingEnv(eval_df))

    check_env(train_env, warn=True)

    AlgoCls = PPO if algorithm == "PPO" else A2C
    model = AlgoCls(
        "MlpPolicy", train_env,
        n_steps=2048,
        batch_size=64,
        n_epochs=10,
        learning_rate=3e-4,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.2,
        ent_coef=0.01,
        verbose=1,
        tensorboard_log="logs/rl_tensorboard/",
        policy_kwargs={"net_arch": [256, 256, 128]},
    )

    eval_callback = EvalCallback(
        eval_env,
        best_model_save_path=output_path.replace(".zip", "_best"),
        log_path="logs/rl_eval/",
        eval_freq=10_000,
        deterministic=True,
        render=False,
    )

    model.learn(total_timesteps=timesteps, callback=eval_callback, progress_bar=True)
    model.save(output_path)
    print(f"Model saved to {output_path}")
    return model


class RLInference:
    """
    Wraps a trained RL model for production inference.
    Called on each new candle to get the agent's action.
    """

    ACTION_MAP = {
        0: "hold",
        1: "open_long",
        2: "open_short",
        3: "close",
        4: "add_long",
        5: "scale_out",
    }

    def __init__(self, model_path: str):
        if not SB3_AVAILABLE:
            raise ImportError("stable-baselines3 not installed")
        self.model = PPO.load(model_path)

    def predict(self, obs: np.ndarray, deterministic: bool = True) -> dict:
        action, _ = self.model.predict(obs, deterministic=deterministic)
        return {
            "action": int(action),
            "label": self.ACTION_MAP.get(int(action), "unknown"),
        }
