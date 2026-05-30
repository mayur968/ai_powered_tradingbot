"""
services/sentiment/analyzer.py

Multi-source sentiment analysis pipeline for trading signals.

Sources:
  - Twitter/X: keyword mentions + cashtag sentiment
  - Reddit: r/CryptoCurrency, r/stocks, r/wallstreetbets, r/Bitcoin
  - News: Google News RSS + NewsAPI
  - Fear & Greed Index: alternative.me API (crypto)

Models:
  - FinBERT (ProsusAI/finbert) — finance-tuned BERT for news/articles
  - VADER — rule-based, fast, good for short social posts
  - Ensemble: 0.6 * FinBERT + 0.4 * VADER for final score

Output:
  SentimentResult with score (-1 to +1), label, source breakdown,
  and signal_strength (how much sentiment should influence trading).
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional
from collections import deque
import httpx
from loguru import logger

try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    VADER_AVAILABLE = True
except ImportError:
    VADER_AVAILABLE = False
    logger.warning("vaderSentiment not installed. pip install vaderSentiment")

try:
    from transformers import pipeline as hf_pipeline
    FINBERT_AVAILABLE = True
except ImportError:
    FINBERT_AVAILABLE = False
    logger.warning("transformers not installed — FinBERT unavailable. pip install transformers")


# ── Data models ───────────────────────────────────────────────────────────────

@dataclass
class SentimentResult:
    source: str                    # "twitter" | "reddit" | "news" | "combined"
    symbol: str
    score: float                   # -1.0 (very bearish) to +1.0 (very bullish)
    label: str                     # "bearish" | "neutral" | "bullish"
    magnitude: float               # 0.0–1.0 confidence of the signal
    sample_count: int              # Number of texts analysed
    timestamp: int
    breakdown: dict = field(default_factory=dict)  # per-source sub-scores

    @property
    def signal_strength(self) -> float:
        """
        How strongly should this sentiment influence trading?
        Strong consensus (high magnitude + clear direction) = higher weight.
        """
        return self.magnitude * abs(self.score)

    @property
    def is_extreme(self) -> bool:
        return abs(self.score) > 0.7 and self.magnitude > 0.6


@dataclass
class FearGreedResult:
    value: int              # 0 (Extreme Fear) → 100 (Extreme Greed)
    label: str              # "Extreme Fear" | "Fear" | "Neutral" | "Greed" | "Extreme Greed"
    timestamp: int
    previous_day: int
    previous_week: int

    @property
    def score(self) -> float:
        """Normalise to -1→+1 scale for consistency with SentimentResult."""
        return (self.value - 50) / 50

    @property
    def is_contrarian_buy(self) -> bool:
        return self.value <= 20  # Extreme fear — historically good buy zone

    @property
    def is_contrarian_sell(self) -> bool:
        return self.value >= 80  # Extreme greed — historically risky zone


# ── NLP models ────────────────────────────────────────────────────────────────

class VaderScorer:
    """Fast rule-based sentiment — best for short social posts."""

    def __init__(self):
        if not VADER_AVAILABLE:
            raise ImportError("vaderSentiment not installed")
        self.analyzer = SentimentIntensityAnalyzer()

    def score(self, texts: list[str]) -> float:
        if not texts:
            return 0.0
        scores = [self.analyzer.polarity_scores(t)["compound"] for t in texts]
        return sum(scores) / len(scores)


class FinBERTScorer:
    """
    ProsusAI/finbert — finance-tuned BERT.
    Slower but more accurate on news/analyst content.
    Lazy-loaded to avoid slow startup.
    """

    MODEL_NAME = "ProsusAI/finbert"

    def __init__(self):
        if not FINBERT_AVAILABLE:
            raise ImportError("transformers not installed")
        self._pipe = None

    def _load(self):
        if self._pipe is None:
            logger.info("Loading FinBERT model (first call — may take 30s)...")
            self._pipe = hf_pipeline(
                "text-classification",
                model=self.MODEL_NAME,
                tokenizer=self.MODEL_NAME,
                device=-1,     # CPU; set to 0 for GPU
                top_k=None,
                truncation=True,
                max_length=512,
            )
            logger.success("FinBERT loaded")

    def score(self, texts: list[str], batch_size: int = 16) -> float:
        if not texts:
            return 0.0
        self._load()

        label_map = {"positive": 1.0, "neutral": 0.0, "negative": -1.0}
        total = 0.0
        count = 0

        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            try:
                results = self._pipe(batch)
                for result in results:
                    if isinstance(result, list):
                        best = max(result, key=lambda x: x["score"])
                    else:
                        best = result
                    label = best["label"].lower()
                    confidence = best["score"]
                    total += label_map.get(label, 0.0) * confidence
                    count += 1
            except Exception as e:
                logger.warning(f"FinBERT batch error: {e}")

        return total / count if count > 0 else 0.0


# ── Data fetchers ─────────────────────────────────────────────────────────────

class FearGreedFetcher:
    """
    Crypto Fear & Greed Index from alternative.me.
    Free API, updated daily. No auth required.
    """

    URL = "https://api.alternative.me/fng/?limit=7"

    async def fetch(self) -> Optional[FearGreedResult]:
        async with httpx.AsyncClient(timeout=10) as client:
            try:
                resp = await client.get(self.URL)
                data = resp.json()["data"]
                today = data[0]
                yesterday = data[1] if len(data) > 1 else today
                week_ago = data[6] if len(data) > 6 else yesterday

                return FearGreedResult(
                    value=int(today["value"]),
                    label=today["value_classification"],
                    timestamp=int(today["timestamp"]),
                    previous_day=int(yesterday["value"]),
                    previous_week=int(week_ago["value"]),
                )
            except Exception as e:
                logger.warning(f"Fear & Greed fetch error: {e}")
                return None


class NewsFetcher:
    """
    Fetches news headlines for a symbol using NewsAPI.
    Rate limit: 100 requests/day on free plan.
    """

    BASE = "https://newsapi.org/v2/everything"

    def __init__(self, api_key: str):
        self.api_key = api_key

    async def fetch_headlines(
        self, query: str, max_articles: int = 20
    ) -> list[str]:
        if not self.api_key:
            return []

        params = {
            "q": query,
            "apiKey": self.api_key,
            "language": "en",
            "sortBy": "publishedAt",
            "pageSize": max_articles,
        }

        async with httpx.AsyncClient(timeout=15) as client:
            try:
                resp = await client.get(self.BASE, params=params)
                articles = resp.json().get("articles", [])
                return [
                    f"{a['title']}. {a.get('description', '')}"
                    for a in articles if a.get("title")
                ]
            except Exception as e:
                logger.warning(f"NewsAPI fetch error: {e}")
                return []


class RedditFetcher:
    """
    Fetches top posts from relevant subreddits.
    Uses public JSON endpoints — no auth required.
    """

    SUBREDDIT_MAP = {
        "BTC": ["Bitcoin", "CryptoCurrency"],
        "ETH": ["ethereum", "CryptoCurrency"],
        "default": ["CryptoCurrency", "wallstreetbets"],
        "stocks": ["stocks", "investing", "StockMarket"],
    }

    async def fetch_posts(self, symbol: str, limit: int = 25) -> list[str]:
        coin_map = {"BTC": "BTC", "ETH": "ETH"}
        key = coin_map.get(symbol.upper().replace("USDT", ""), "default")
        subreddits = self.SUBREDDIT_MAP.get(key, self.SUBREDDIT_MAP["default"])

        texts = []
        async with httpx.AsyncClient(
            headers={"User-Agent": "trading-bot-sentiment/1.0"},
            timeout=15
        ) as client:
            for sr in subreddits:
                try:
                    resp = await client.get(
                        f"https://www.reddit.com/r/{sr}/hot.json?limit={limit}"
                    )
                    posts = resp.json().get("data", {}).get("children", [])
                    for post in posts:
                        d = post.get("data", {})
                        title = d.get("title", "")
                        text = d.get("selftext", "")[:300]
                        combined = f"{title}. {text}".strip()
                        if symbol.lower() in combined.lower() or symbol.replace("USDT","").lower() in combined.lower():
                            texts.append(combined)
                except Exception as e:
                    logger.warning(f"Reddit fetch error r/{sr}: {e}")

        return texts[:50]


# ── Main analyzer ─────────────────────────────────────────────────────────────

class SentimentAnalyzer:
    """
    Combines all sentiment sources into a single signal.

    Usage:
        analyzer = SentimentAnalyzer(news_api_key="...")
        result = await analyzer.analyze("BTCUSDT")
        print(result.score, result.label, result.signal_strength)
    """

    VADER_WEIGHT = 0.4
    FINBERT_WEIGHT = 0.6

    def __init__(
        self,
        news_api_key: str = "",
        use_finbert: bool = True,
        cache_ttl: int = 300,    # Cache results 5 minutes
    ):
        self.cache: dict[str, tuple] = {}  # symbol → (result, expire_ts)
        self.cache_ttl = cache_ttl

        self.vader = VaderScorer() if VADER_AVAILABLE else None
        self.finbert = FinBERTScorer() if (use_finbert and FINBERT_AVAILABLE) else None

        self.news_fetcher = NewsFetcher(news_api_key) if news_api_key else None
        self.reddit_fetcher = RedditFetcher()
        self.fear_greed_fetcher = FearGreedFetcher()

    async def analyze(self, symbol: str) -> SentimentResult:
        """Run full sentiment analysis pipeline for a symbol."""

        # Cache check
        cached = self.cache.get(symbol)
        if cached and cached[1] > time.time():
            return cached[0]

        clean_sym = symbol.replace("USDT", "").replace("USD", "").replace("/", "")

        # Fetch data in parallel
        tasks = [
            self.reddit_fetcher.fetch_posts(clean_sym),
        ]
        if self.news_fetcher:
            tasks.append(self.news_fetcher.fetch_headlines(f"{clean_sym} crypto price"))

        results = await asyncio.gather(*tasks, return_exceptions=True)
        reddit_texts = results[0] if not isinstance(results[0], Exception) else []
        news_texts = results[1] if len(results) > 1 and not isinstance(results[1], Exception) else []

        all_texts = reddit_texts + news_texts

        breakdown = {}
        composite_score = 0.0

        if all_texts:
            # VADER score (fast)
            if self.vader:
                vader_score = self.vader.score(all_texts)
                breakdown["vader"] = round(vader_score, 4)

            # FinBERT score (accurate, slow)
            if self.finbert and news_texts:
                finbert_score = self.finbert.score(news_texts[:20])  # Limit for speed
                breakdown["finbert"] = round(finbert_score, 4)

            # Ensemble
            if "vader" in breakdown and "finbert" in breakdown:
                composite_score = (
                    self.VADER_WEIGHT * breakdown["vader"]
                    + self.FINBERT_WEIGHT * breakdown["finbert"]
                )
            elif "vader" in breakdown:
                composite_score = breakdown["vader"]
            elif "finbert" in breakdown:
                composite_score = breakdown["finbert"]

        breakdown["reddit_count"] = len(reddit_texts)
        breakdown["news_count"] = len(news_texts)

        label = "bullish" if composite_score > 0.1 else "bearish" if composite_score < -0.1 else "neutral"
        magnitude = min(1.0, len(all_texts) / 50) * min(1.0, abs(composite_score) * 2)

        result = SentimentResult(
            source="combined",
            symbol=symbol,
            score=round(composite_score, 4),
            label=label,
            magnitude=round(magnitude, 4),
            sample_count=len(all_texts),
            timestamp=int(time.time()),
            breakdown=breakdown,
        )

        self.cache[symbol] = (result, time.time() + self.cache_ttl)
        logger.info(
            f"Sentiment {symbol}: {label} ({composite_score:+.3f}) "
            f"n={len(all_texts)} magnitude={magnitude:.2f}"
        )
        return result

    async def get_fear_greed(self) -> Optional[FearGreedResult]:
        return await self.fear_greed_fetcher.fetch()

    async def analyze_multiple(self, symbols: list[str]) -> dict[str, SentimentResult]:
        """Analyse multiple symbols concurrently."""
        tasks = [self.analyze(sym) for sym in symbols]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return {
            sym: res for sym, res in zip(symbols, results)
            if not isinstance(res, Exception)
        }
