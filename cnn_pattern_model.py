"""
ai_models/cnn_pattern/model.py

CNN-based chart pattern recognition.
Converts OHLCV data → candlestick chart image → pattern classification.

Detected patterns:
  head_and_shoulders, inverse_head_and_shoulders,
  double_top, double_bottom,
  ascending_triangle, descending_triangle, symmetrical_triangle,
  bull_flag, bear_flag, pennant,
  cup_and_handle, rising_wedge, falling_wedge

Architecture:
  EfficientNet-B0 backbone (pretrained ImageNet) → custom classification head.
  Fine-tuned on synthetic + real candlestick chart images.

Training pipeline:  python -m ai_models.cnn_pattern.train
Inference:          PatternClassifier(model_path).predict(df)
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from torchvision import models, transforms
from PIL import Image, ImageDraw
import numpy as np
import pandas as pd
import io
from dataclasses import dataclass
from typing import Optional
import math


# ── Pattern definitions ───────────────────────────────────────────────────────

PATTERNS = [
    "no_pattern",
    "head_and_shoulders",
    "inverse_head_and_shoulders",
    "double_top",
    "double_bottom",
    "ascending_triangle",
    "descending_triangle",
    "symmetrical_triangle",
    "bull_flag",
    "bear_flag",
    "pennant",
    "cup_and_handle",
    "rising_wedge",
    "falling_wedge",
]

PATTERN_BIAS = {
    "no_pattern": "neutral",
    "head_and_shoulders": "bearish",
    "inverse_head_and_shoulders": "bullish",
    "double_top": "bearish",
    "double_bottom": "bullish",
    "ascending_triangle": "bullish",
    "descending_triangle": "bearish",
    "symmetrical_triangle": "neutral",
    "bull_flag": "bullish",
    "bear_flag": "bearish",
    "pennant": "neutral",
    "cup_and_handle": "bullish",
    "rising_wedge": "bearish",
    "falling_wedge": "bullish",
}


@dataclass
class PatternResult:
    pattern: str
    confidence: float
    bias: str
    top_3: list[dict]    # [{pattern, confidence}, ...]
    bounding_bar_start: int
    bounding_bar_end: int


# ── Chart renderer ────────────────────────────────────────────────────────────

class CandlestickRenderer:
    """
    Renders OHLCV data as a clean candlestick chart image for CNN input.
    Outputs a PIL Image — no axes, no labels, no volume bars.
    The model learns pure price geometry.
    """

    IMG_SIZE = (224, 224)     # EfficientNet standard input
    BG_COLOR = (15, 15, 20)   # Near-black background
    UP_COLOR = (40, 200, 120)  # Green candle body
    DOWN_COLOR = (220, 60, 60) # Red candle body
    WICK_COLOR = (160, 160, 170)

    def render(self, df: pd.DataFrame, lookback: int = 60) -> Image.Image:
        """
        Render last `lookback` candles as a PIL Image ready for model inference.
        """
        df = df.tail(lookback).copy().reset_index(drop=True)
        img = Image.new("RGB", self.IMG_SIZE, self.BG_COLOR)
        draw = ImageDraw.Draw(img)

        W, H = self.IMG_SIZE
        n = len(df)
        if n == 0:
            return img

        price_min = df["low"].min()
        price_max = df["high"].max()
        price_range = price_max - price_min or 1.0

        padding_x = 4
        padding_y = 10
        usable_w = W - 2 * padding_x
        usable_h = H - 2 * padding_y

        candle_w = max(1, usable_w / n - 1)
        gap = usable_w / n

        def price_to_y(p: float) -> float:
            return padding_y + usable_h * (1 - (p - price_min) / price_range)

        for i, row in df.iterrows():
            x_center = padding_x + i * gap + gap / 2
            x_left = x_center - candle_w / 2
            x_right = x_center + candle_w / 2

            y_open = price_to_y(row["open"])
            y_close = price_to_y(row["close"])
            y_high = price_to_y(row["high"])
            y_low = price_to_y(row["low"])

            is_up = row["close"] >= row["open"]
            body_color = self.UP_COLOR if is_up else self.DOWN_COLOR

            # Wick
            draw.line([(x_center, y_high), (x_center, y_low)],
                      fill=self.WICK_COLOR, width=1)

            # Body (min height 1px)
            y_top = min(y_open, y_close)
            y_bot = max(y_open, y_close)
            if y_bot - y_top < 1:
                y_bot = y_top + 1
            draw.rectangle([x_left, y_top, x_right, y_bot], fill=body_color)

        return img

    def to_tensor(self, img: Image.Image) -> torch.Tensor:
        transform = transforms.Compose([
            transforms.Resize(self.IMG_SIZE),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406],
                                 std=[0.229, 0.224, 0.225]),
        ])
        return transform(img).unsqueeze(0)  # (1, 3, 224, 224)


# ── Model ─────────────────────────────────────────────────────────────────────

class ChartPatternCNN(nn.Module):
    """
    EfficientNet-B0 backbone + custom head for chart pattern classification.
    Pretrained on ImageNet, fine-tuned on candlestick chart images.
    """

    def __init__(self, num_classes: int = len(PATTERNS), pretrained: bool = False):
        super().__init__()

        # Backbone
        weights = models.EfficientNet_B0_Weights.DEFAULT if pretrained else None
        backbone = models.efficientnet_b0(weights=weights)

        # Remove the original classifier
        self.features = backbone.features
        self.avgpool = backbone.avgpool

        # Custom classification head with dropout for regularisation
        feature_dim = 1280  # EfficientNet-B0 output features
        self.classifier = nn.Sequential(
            nn.Dropout(p=0.4),
            nn.Linear(feature_dim, 256),
            nn.SiLU(),
            nn.Dropout(p=0.3),
            nn.Linear(256, num_classes),
        )

    def forward(self, x: torch.Tensor):
        x = self.features(x)
        x = self.avgpool(x)
        x = torch.flatten(x, 1)
        return self.classifier(x)


# ── Training data generator ───────────────────────────────────────────────────

class SyntheticPatternGenerator:
    """
    Generates synthetic OHLCV DataFrames that contain specific patterns.
    Used to bootstrap CNN training before real chart data is available.

    Usage:
        gen = SyntheticPatternGenerator()
        df, label = gen.generate("double_top")
        img = CandlestickRenderer().render(df)
    """

    def __init__(self, n_candles: int = 60, base_price: float = 100.0, noise: float = 0.3):
        self.n = n_candles
        self.base = base_price
        self.noise = noise

    def generate(self, pattern: str) -> tuple[pd.DataFrame, str]:
        if hasattr(self, f"_gen_{pattern}"):
            prices = getattr(self, f"_gen_{pattern}")()
        else:
            prices = self._gen_no_pattern()
        df = self._prices_to_ohlcv(prices)
        return df, pattern

    def _add_noise(self, prices: np.ndarray) -> np.ndarray:
        noise = np.random.normal(0, self.noise, len(prices))
        return prices + noise

    def _prices_to_ohlcv(self, closes: np.ndarray) -> pd.DataFrame:
        records = []
        for i, c in enumerate(closes):
            spread = abs(c) * 0.008 + 0.1
            o = c + np.random.uniform(-spread, spread)
            h = max(o, c) + abs(np.random.normal(0, spread * 0.5))
            l = min(o, c) - abs(np.random.normal(0, spread * 0.5))
            v = abs(np.random.normal(1000, 200))
            records.append({"open": o, "high": h, "low": l, "close": c, "volume": v})
        return pd.DataFrame(records)

    def _gen_no_pattern(self) -> np.ndarray:
        return self._add_noise(self.base + np.cumsum(np.random.normal(0, 0.5, self.n)))

    def _gen_double_top(self) -> np.ndarray:
        x = np.linspace(0, 1, self.n)
        # Rise → peak → pullback → second peak → breakdown
        segment = [
            (0.0, 0.35, self.base, self.base + 10),      # Rise to first peak
            (0.35, 0.45, self.base + 10, self.base + 6), # Pullback
            (0.45, 0.65, self.base + 6, self.base + 10), # Rise to second peak
            (0.65, 1.0, self.base + 10, self.base - 2),  # Breakdown
        ]
        prices = np.zeros(self.n)
        for x0, x1, p0, p1 in segment:
            mask = (x >= x0) & (x <= x1)
            prices[mask] = np.linspace(p0, p1, mask.sum())
        return self._add_noise(prices)

    def _gen_double_bottom(self) -> np.ndarray:
        x = np.linspace(0, 1, self.n)
        segment = [
            (0.0, 0.35, self.base, self.base - 10),
            (0.35, 0.45, self.base - 10, self.base - 6),
            (0.45, 0.65, self.base - 6, self.base - 10),
            (0.65, 1.0, self.base - 10, self.base + 2),
        ]
        prices = np.zeros(self.n)
        for x0, x1, p0, p1 in segment:
            mask = (x >= x0) & (x <= x1)
            prices[mask] = np.linspace(p0, p1, mask.sum())
        return self._add_noise(prices)

    def _gen_head_and_shoulders(self) -> np.ndarray:
        t = np.linspace(0, 2 * math.pi, self.n)
        prices = (
            self.base
            + 4 * np.sin(t)                     # Left shoulder
            + 3 * np.sin(2 * t - 0.5)           # Head (taller)
            + 2 * np.sin(3 * t - 1.0)           # Right shoulder
            - np.linspace(0, 5, self.n)         # Downward trend after
        )
        return self._add_noise(prices)

    def _gen_ascending_triangle(self) -> np.ndarray:
        x = np.linspace(0, 1, self.n)
        resistance = self.base + 10
        rising_support = self.base + x * 8
        prices = (resistance + rising_support) / 2 + np.sin(x * 20) * 2
        prices[int(self.n * 0.8):] = resistance + np.linspace(0, 5, self.n - int(self.n * 0.8))
        return self._add_noise(prices)

    def _gen_bull_flag(self) -> np.ndarray:
        pole = np.linspace(self.base, self.base + 15, int(self.n * 0.4))
        flag_x = np.linspace(0, 1, int(self.n * 0.4))
        flag = self.base + 15 - flag_x * 4 + np.sin(flag_x * 30) * 1.5
        breakout = np.linspace(self.base + 11, self.base + 22, self.n - len(pole) - len(flag))
        return self._add_noise(np.concatenate([pole, flag, breakout]))

    def _gen_cup_and_handle(self) -> np.ndarray:
        x = np.linspace(0, math.pi, int(self.n * 0.75))
        cup = self.base + 5 - 8 * np.sin(x)   # U-shape (sin 0→pi dips down)
        handle_x = np.linspace(0, 1, self.n - len(cup))
        handle = self.base + 5 - handle_x * 2 + handle_x * 3  # Slight dip then up
        return self._add_noise(np.concatenate([cup, handle]))


# ── Inference wrapper ─────────────────────────────────────────────────────────

class PatternClassifier:
    """
    Production inference wrapper. Loads trained weights, renders chart,
    runs CNN, returns PatternResult.

    Usage:
        clf = PatternClassifier("ai_models/cnn_pattern/best_model.pth")
        result = clf.predict(df)
        print(result.pattern, result.confidence)
    """

    def __init__(self, model_path: str, device: str = "cpu"):
        self.device = torch.device(device)
        self.model = ChartPatternCNN(num_classes=len(PATTERNS))
        ckpt = torch.load(model_path, map_location=self.device)
        self.model.load_state_dict(ckpt["model_state_dict"])
        self.model.eval()
        self.renderer = CandlestickRenderer()

    @torch.no_grad()
    def predict(self, df: pd.DataFrame, lookback: int = 60) -> PatternResult:
        img = self.renderer.render(df, lookback=lookback)
        tensor = self.renderer.to_tensor(img).to(self.device)

        logits = self.model(tensor)
        probs = F.softmax(logits, dim=-1).squeeze().cpu().numpy()

        top_idx = int(np.argmax(probs))
        top_3 = sorted(
            [{"pattern": PATTERNS[i], "confidence": float(probs[i])} for i in range(len(PATTERNS))],
            key=lambda x: x["confidence"], reverse=True
        )[:3]

        pattern = PATTERNS[top_idx]
        return PatternResult(
            pattern=pattern,
            confidence=float(probs[top_idx]),
            bias=PATTERN_BIAS.get(pattern, "neutral"),
            top_3=top_3,
            bounding_bar_start=max(0, len(df) - lookback),
            bounding_bar_end=len(df) - 1,
        )

    def predict_multi_window(
        self, df: pd.DataFrame, windows: list[int] = [30, 60, 100]
    ) -> dict:
        """
        Run prediction across multiple lookback windows and return the
        highest-confidence detection. Helps catch patterns at different scales.
        """
        results = []
        for w in windows:
            if len(df) >= w:
                r = self.predict(df, lookback=w)
                if r.pattern != "no_pattern":
                    results.append((r, w))

        if not results:
            return {"pattern": "no_pattern", "confidence": 0.0, "bias": "neutral", "window": 0}

        best = max(results, key=lambda x: x[0].confidence)
        r, w = best
        return {
            "pattern": r.pattern,
            "confidence": r.confidence,
            "bias": r.bias,
            "window": w,
            "top_3": r.top_3,
        }
