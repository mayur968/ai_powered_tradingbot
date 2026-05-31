"""
services/notifications/alerts.py

Multi-channel alert system for trade signals, executions, and risk events.

Channels:
  - Telegram bot (most responsive — send message + chart image)
  - Discord webhook (good for team setups)
  - Console logger (always on, fallback)

Alert types:
  - New trade signal (entry/SL/TP + confidence)
  - Trade executed (paper or live)
  - Trade closed (P&L + outcome)
  - Risk warning (drawdown, daily loss limit approaching)
  - Emergency stop triggered
  - Daily performance summary
"""

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Optional
from loguru import logger
import httpx

from services.ai_engine.signal_generator import TradeSignal
from services.execution.order_manager import TradeExecution


class AlertLevel(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class Alert:
    level: AlertLevel
    title: str
    body: str
    symbol: Optional[str] = None
    image_path: Optional[str] = None   # Chart screenshot for Telegram


# ── Formatters ────────────────────────────────────────────────────────────────

def format_signal_alert(signal: TradeSignal, mode: str = "paper") -> Alert:
    direction_emoji = "" if signal.direction.value == "long" else ""
    confidence_bar = "█" * int(signal.confidence * 10) + "░" * (10 - int(signal.confidence * 10))

    body = (
        f"{'LONG' if signal.direction.value == 'long' else 'SHORT'} {signal.symbol} [{signal.timeframe}]\n"
        f"Confidence: {signal.confidence:.0%} [{confidence_bar}]\n"
        f"Strength: {signal.strength.value.replace('_', ' ').title()}\n\n"
        f"Entry:    {signal.entry_price:,.4f}\n"
        f"Stop:     {signal.stop_loss:,.4f}\n"
        f"TP1:      {signal.take_profit_1:,.4f}\n"
        f"TP3:      {signal.take_profit_3:,.4f}\n"
        f"R:R:      1:{signal.risk_reward}\n\n"
        f"Reasons:\n" + "\n".join(f"  - {r}" for r in signal.smc_confirmations[:3]) + "\n\n"
        f"Mode: {'PAPER' if mode == 'paper' else 'LIVE'}"
    )

    return Alert(
        level=AlertLevel.INFO,
        title=f"New {'LONG' if signal.direction.value == 'long' else 'SHORT'} Signal — {signal.symbol}",
        body=body,
        symbol=signal.symbol,
    )


def format_trade_closed_alert(
    symbol: str, direction: str, pnl: float, pnl_pct: float, exit_reason: str
) -> Alert:
    outcome = "WIN" if pnl > 0 else "LOSS"
    sign = "+" if pnl >= 0 else ""

    body = (
        f"{direction.upper()} {symbol}\n"
        f"Outcome: {outcome}\n"
        f"P&L: {sign}${pnl:.2f} ({sign}{pnl_pct:.2f}%)\n"
        f"Exit reason: {exit_reason.replace('_', ' ').title()}"
    )

    return Alert(
        level=AlertLevel.SUCCESS if pnl > 0 else AlertLevel.WARNING,
        title=f"{outcome} — {symbol}",
        body=body,
        symbol=symbol,
    )


def format_risk_warning(reason: str, current_pct: float, limit_pct: float) -> Alert:
    body = (
        f"Risk threshold approaching\n"
        f"Reason: {reason}\n"
        f"Current: {current_pct:.1f}%\n"
        f"Limit: {limit_pct:.1f}%\n\n"
        f"Trading will be halted at limit."
    )
    return Alert(
        level=AlertLevel.WARNING,
        title="Risk Warning",
        body=body,
    )


def format_daily_summary(
    total_trades: int, wins: int, losses: int, pnl: float, drawdown: float
) -> Alert:
    win_rate = wins / total_trades * 100 if total_trades else 0
    sign = "+" if pnl >= 0 else ""
    body = (
        f"Daily P&L: {sign}${pnl:.2f}\n"
        f"Trades: {total_trades} ({wins}W / {losses}L)\n"
        f"Win rate: {win_rate:.0f}%\n"
        f"Max drawdown: {drawdown:.1f}%"
    )
    return Alert(
        level=AlertLevel.SUCCESS if pnl >= 0 else AlertLevel.WARNING,
        title="Daily Summary",
        body=body,
    )


# ── Channel implementations ───────────────────────────────────────────────────

class TelegramNotifier:
    """
    Sends alerts to a Telegram chat via Bot API.
    Supports text + photo messages (chart screenshots).

    Setup:
      1. Create a bot via @BotFather → get token
      2. Send /start to your bot → get chat_id
      3. Set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID in .env
    """

    BASE = "https://api.telegram.org/bot{token}"

    LEVEL_PREFIX = {
        AlertLevel.INFO: "",
        AlertLevel.SUCCESS: "",
        AlertLevel.WARNING: "",
        AlertLevel.CRITICAL: "",
    }

    def __init__(self, token: str, chat_id: str):
        self.token = token
        self.chat_id = chat_id
        self.base_url = self.BASE.format(token=token)

    async def send(self, alert: Alert):
        prefix = self.LEVEL_PREFIX.get(alert.level, "")
        text = f"{prefix} *{alert.title}*\n\n```\n{alert.body}\n```"

        async with httpx.AsyncClient(timeout=10) as client:
            try:
                if alert.image_path:
                    await self._send_photo(client, text, alert.image_path)
                else:
                    await self._send_message(client, text)
            except Exception as e:
                logger.error(f"Telegram send error: {e}")

    async def _send_message(self, client: httpx.AsyncClient, text: str):
        resp = await client.post(
            f"{self.base_url}/sendMessage",
            json={
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            }
        )
        if resp.status_code != 200:
            logger.warning(f"Telegram error: {resp.text}")

    async def _send_photo(self, client: httpx.AsyncClient, caption: str, image_path: str):
        with open(image_path, "rb") as f:
            resp = await client.post(
                f"{self.base_url}/sendPhoto",
                data={"chat_id": self.chat_id, "caption": caption[:1024], "parse_mode": "Markdown"},
                files={"photo": f},
            )
        if resp.status_code != 200:
            logger.warning(f"Telegram photo error: {resp.text}")


class DiscordNotifier:
    """
    Sends alerts to a Discord channel via webhook.

    Setup:
      Discord server → Channel settings → Integrations → Webhooks → Copy URL
      Set DISCORD_WEBHOOK_URL in .env
    """

    COLOR_MAP = {
        AlertLevel.INFO: 0x378ADD,       # Blue
        AlertLevel.SUCCESS: 0x1D9E75,    # Green
        AlertLevel.WARNING: 0xBA7517,    # Amber
        AlertLevel.CRITICAL: 0xE24B4A,   # Red
    }

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    async def send(self, alert: Alert):
        embed = {
            "title": alert.title,
            "description": f"```\n{alert.body}\n```",
            "color": self.COLOR_MAP.get(alert.level, 0x888780),
            "footer": {"text": "AI Trading Bot"},
        }

        payload = {"embeds": [embed]}

        async with httpx.AsyncClient(timeout=10) as client:
            try:
                resp = await client.post(self.webhook_url, json=payload)
                if resp.status_code not in (200, 204):
                    logger.warning(f"Discord webhook error: {resp.status_code} {resp.text}")
            except Exception as e:
                logger.error(f"Discord send error: {e}")


# ── Alert manager ─────────────────────────────────────────────────────────────

class AlertManager:
    """
    Manages all notification channels.
    Deduplicates alerts (same title + symbol within cooldown period).

    Usage:
        alerts = AlertManager()
        alerts.add_telegram(token="...", chat_id="...")
        alerts.add_discord(webhook_url="...")

        signal = SignalGenerator().generate(df, "BTCUSDT")
        await alerts.send_signal(signal, mode="paper")
    """

    def __init__(self, cooldown_seconds: int = 60):
        self.channels: list = []
        self.cooldown = cooldown_seconds
        self._sent_cache: dict[str, float] = {}  # key → timestamp

    def add_telegram(self, token: str, chat_id: str):
        if token and chat_id:
            self.channels.append(TelegramNotifier(token, chat_id))
            logger.info("Telegram notifier added")

    def add_discord(self, webhook_url: str):
        if webhook_url:
            self.channels.append(DiscordNotifier(webhook_url))
            logger.info("Discord notifier added")

    async def send(self, alert: Alert):
        """Send to all channels with deduplication."""
        dedup_key = f"{alert.title}:{alert.symbol}"
        import time
        now = time.time()

        if dedup_key in self._sent_cache:
            if now - self._sent_cache[dedup_key] < self.cooldown:
                logger.debug(f"Alert suppressed (cooldown): {alert.title}")
                return

        self._sent_cache[dedup_key] = now

        # Always log
        log_fn = {
            AlertLevel.INFO: logger.info,
            AlertLevel.SUCCESS: logger.success,
            AlertLevel.WARNING: logger.warning,
            AlertLevel.CRITICAL: logger.critical,
        }.get(alert.level, logger.info)
        log_fn(f"[ALERT] {alert.title}: {alert.body[:100]}")

        # Send to channels concurrently
        if self.channels:
            await asyncio.gather(
                *[ch.send(alert) for ch in self.channels],
                return_exceptions=True,
            )

    async def send_signal(self, signal: TradeSignal, mode: str = "paper"):
        alert = format_signal_alert(signal, mode)
        await self.send(alert)

    async def send_trade_closed(
        self, symbol: str, direction: str, pnl: float, pnl_pct: float, exit_reason: str
    ):
        alert = format_trade_closed_alert(symbol, direction, pnl, pnl_pct, exit_reason)
        await self.send(alert)

    async def send_risk_warning(self, reason: str, current_pct: float, limit_pct: float):
        alert = format_risk_warning(reason, current_pct, limit_pct)
        await self.send(alert)

    async def send_daily_summary(
        self, total_trades: int, wins: int, losses: int, pnl: float, drawdown: float
    ):
        alert = format_daily_summary(total_trades, wins, losses, pnl, drawdown)
        await self.send(alert)

    async def send_emergency_stop(self, reason: str = ""):
        alert = Alert(
            level=AlertLevel.CRITICAL,
            title="EMERGENCY STOP TRIGGERED",
            body=f"All trading halted immediately.\n{reason}",
        )
        await self.send(alert)
