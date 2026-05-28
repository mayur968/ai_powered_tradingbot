"""
ai_models/lstm_forecast/model.py

LSTM + Attention price forecasting model.
Predicts next N candles directional probability (up/down/sideways).

Architecture:
  Input  → Bidirectional LSTM × 2 → Attention → Dense → Softmax
  Input features: OHLCV + computed indicators (RSI, MACD, ATR, etc.)
  Output: [P(up), P(down), P(sideways)] probability distribution

Training:
  python -m ai_models.lstm_forecast.train --symbol BTCUSDT --timeframe 1h
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
import numpy as np
import pandas as pd
from dataclasses import dataclass
from typing import Optional


@dataclass
class ModelConfig:
    input_features: int = 20       # Number of input features per timestep
    sequence_length: int = 60      # Lookback window (candles)
    hidden_size: int = 256         # LSTM hidden units
    num_layers: int = 2            # LSTM layers
    dropout: float = 0.3
    output_classes: int = 3        # up / down / sideways
    prediction_horizon: int = 5    # Bars ahead to predict


class AttentionLayer(nn.Module):
    """Scaled dot-product attention over LSTM outputs."""

    def __init__(self, hidden_size: int):
        super().__init__()
        self.attn = nn.Linear(hidden_size * 2, 1)  # *2 for bidirectional

    def forward(self, lstm_out: torch.Tensor) -> torch.Tensor:
        # lstm_out: (batch, seq_len, hidden*2)
        scores = self.attn(lstm_out)          # (batch, seq_len, 1)
        weights = F.softmax(scores, dim=1)    # (batch, seq_len, 1)
        context = (lstm_out * weights).sum(dim=1)  # (batch, hidden*2)
        return context, weights.squeeze(-1)


class PriceForecastLSTM(nn.Module):
    """
    Bidirectional LSTM with attention for market direction prediction.

    Output:
        logits: (batch, 3) — raw scores for [up, down, sideways]
        probs:  (batch, 3) — softmax probabilities
        attn_weights: (batch, seq_len) — for visualization
    """

    def __init__(self, config: ModelConfig):
        super().__init__()
        self.config = config

        # Input normalisation
        self.input_norm = nn.LayerNorm(config.input_features)

        # Bidirectional LSTM stack
        self.lstm = nn.LSTM(
            input_size=config.input_features,
            hidden_size=config.hidden_size,
            num_layers=config.num_layers,
            batch_first=True,
            bidirectional=True,
            dropout=config.dropout if config.num_layers > 1 else 0,
        )

        self.lstm_dropout = nn.Dropout(config.dropout)
        self.attention = AttentionLayer(config.hidden_size)

        # Classification head
        self.classifier = nn.Sequential(
            nn.Linear(config.hidden_size * 2, 128),
            nn.ReLU(),
            nn.Dropout(config.dropout),
            nn.Linear(128, 64),
            nn.ReLU(),
            nn.Dropout(config.dropout / 2),
            nn.Linear(64, config.output_classes),
        )

    def forward(self, x: torch.Tensor):
        # x: (batch, seq_len, input_features)
        x = self.input_norm(x)
        lstm_out, _ = self.lstm(x)              # (batch, seq_len, hidden*2)
        lstm_out = self.lstm_dropout(lstm_out)
        context, attn_weights = self.attention(lstm_out)
        logits = self.classifier(context)       # (batch, 3)
        probs = F.softmax(logits, dim=-1)
        return logits, probs, attn_weights


class FeatureEngineer:
    """
    Transforms raw OHLCV DataFrames into normalized model input tensors.
    Features: returns, log-returns, RSI, MACD histogram, ATR ratio,
              Bollinger position, volume ratio, price vs VWAP, etc.
    """

    FEATURE_NAMES = [
        "log_return", "high_low_range", "close_open_range",
        "volume_ratio", "volume_log",
        "rsi_norm", "macd_norm", "macd_hist_norm",
        "bb_position", "atr_ratio",
        "ema20_dist", "ema50_dist",
        "body_ratio", "upper_shadow", "lower_shadow",
        "vwap_dist",
        "hlc3_return",
        "volume_price_trend_norm",
        "candle_direction",
        "momentum_3",
    ]

    def __init__(self, sequence_length: int = 60):
        self.seq_len = sequence_length
        self.feature_stats: Optional[dict] = None  # Set during fit

    def fit(self, df: pd.DataFrame):
        """Compute normalisation stats from training data."""
        features = self._compute_features(df)
        self.feature_stats = {
            "mean": features.mean(axis=0),
            "std": features.std(axis=0) + 1e-8,
        }

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        """Returns shape: (N, seq_len, n_features) ready for PyTorch."""
        features = self._compute_features(df)
        if self.feature_stats is not None:
            features = (features - self.feature_stats["mean"]) / self.feature_stats["std"]

        sequences = []
        for i in range(self.seq_len, len(features)):
            sequences.append(features[i - self.seq_len: i])
        return np.array(sequences, dtype=np.float32)

    def _compute_features(self, df: pd.DataFrame) -> np.ndarray:
        c = df["close"].values.astype(float)
        o = df["open"].values.astype(float)
        h = df["high"].values.astype(float)
        l = df["low"].values.astype(float)
        v = df["volume"].values.astype(float)
        n = len(c)

        log_return = np.concatenate([[0], np.log(c[1:] / c[:-1])])
        high_low_range = (h - l) / c
        close_open_range = (c - o) / o
        volume_ratio = v / (pd.Series(v).rolling(20).mean().values + 1e-8)
        volume_log = np.log(v + 1)

        # RSI
        delta = np.diff(c, prepend=c[0])
        gain = np.maximum(delta, 0)
        loss = np.maximum(-delta, 0)
        avg_gain = pd.Series(gain).ewm(span=14).mean().values
        avg_loss = pd.Series(loss).ewm(span=14).mean().values + 1e-10
        rsi = 100 - 100 / (1 + avg_gain / avg_loss)
        rsi_norm = (rsi - 50) / 50

        # MACD
        ema12 = pd.Series(c).ewm(span=12).mean().values
        ema26 = pd.Series(c).ewm(span=26).mean().values
        macd = (ema12 - ema26) / c
        macd_signal = pd.Series(macd).ewm(span=9).mean().values
        macd_hist = macd - macd_signal

        # Bollinger bands
        sma20 = pd.Series(c).rolling(20).mean().values
        std20 = pd.Series(c).rolling(20).std().values + 1e-8
        bb_position = (c - sma20) / (2 * std20)

        # ATR ratio
        tr = np.maximum(h - l, np.maximum(np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))))
        atr = pd.Series(tr).rolling(14).mean().values
        atr_ratio = atr / c

        # EMA distances
        ema20 = pd.Series(c).ewm(span=20).mean().values
        ema50 = pd.Series(c).ewm(span=50).mean().values
        ema20_dist = (c - ema20) / c
        ema50_dist = (c - ema50) / c

        # Candle structure
        body = np.abs(c - o)
        upper_shadow = h - np.maximum(c, o)
        lower_shadow = np.minimum(c, o) - l
        total_range = (h - l) + 1e-8
        body_ratio = body / total_range
        upper_shadow = upper_shadow / total_range
        lower_shadow = lower_shadow / total_range
        candle_direction = np.sign(c - o)

        # VWAP
        tp = (h + l + c) / 3
        vwap = np.cumsum(tp * v) / (np.cumsum(v) + 1e-8)
        vwap_dist = (c - vwap) / c

        hlc3 = (h + l + c) / 3
        hlc3_return = np.concatenate([[0], np.log(hlc3[1:] / hlc3[:-1])])
        vpt = np.cumsum(volume_ratio * log_return)
        vpt_norm = (vpt - vpt.mean()) / (vpt.std() + 1e-8)
        momentum_3 = np.concatenate([[0, 0, 0], (c[3:] - c[:-3]) / c[:-3]])

        feature_matrix = np.column_stack([
            log_return, high_low_range, close_open_range,
            volume_ratio, volume_log,
            rsi_norm, macd, macd_hist,
            bb_position, atr_ratio,
            ema20_dist, ema50_dist,
            body_ratio, upper_shadow, lower_shadow,
            vwap_dist, hlc3_return, vpt_norm,
            candle_direction, momentum_3,
        ])

        # Replace NaN/Inf with 0
        feature_matrix = np.nan_to_num(feature_matrix, nan=0.0, posinf=0.0, neginf=0.0)
        return feature_matrix


class LSTMInference:
    """
    Wraps the trained model for production inference.
    Returns direction + confidence from a raw OHLCV DataFrame.
    """

    DIRECTION_LABELS = ["up", "down", "sideways"]

    def __init__(self, model_path: str, config: ModelConfig, device: str = "cpu"):
        self.config = config
        self.device = torch.device(device)
        self.model = PriceForecastLSTM(config).to(self.device)
        checkpoint = torch.load(model_path, map_location=self.device)
        self.model.load_state_dict(checkpoint["model_state_dict"])
        self.feature_engineer = FeatureEngineer(config.sequence_length)
        self.feature_engineer.feature_stats = checkpoint.get("feature_stats")
        self.model.eval()

    @torch.no_grad()
    def predict(self, df: pd.DataFrame) -> dict:
        """
        Returns:
            direction: "up" | "down" | "sideways"
            confidence: 0.0 – 1.0
            probabilities: {"up": float, "down": float, "sideways": float}
        """
        sequences = self.feature_engineer.transform(df)
        if len(sequences) == 0:
            return {"direction": "sideways", "confidence": 0.33, "probabilities": {}}

        x = torch.tensor(sequences[-1:], dtype=torch.float32).to(self.device)
        _, probs, _ = self.model(x)
        probs_np = probs.squeeze().cpu().numpy()
        best_idx = int(np.argmax(probs_np))

        return {
            "direction": self.DIRECTION_LABELS[best_idx],
            "confidence": float(probs_np[best_idx]),
            "probabilities": dict(zip(self.DIRECTION_LABELS, probs_np.tolist())),
        }
