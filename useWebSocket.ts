// src/hooks/useWebSocket.ts
import { useEffect, useRef, useCallback } from 'react';
import { useTradingStore } from '@/store';

const WS_BASE = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8000';
const RECONNECT_DELAY_MS = 2000;
const MAX_RECONNECT_DELAY_MS = 30000;

export function useWebSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectDelay = useRef(RECONNECT_DELAY_MS);
  const reconnectTimer = useRef<NodeJS.Timeout | null>(null);
  const isMounted = useRef(true);

  const {
    activeSymbol, activeTimeframe,
    appendCandle, setZones, addSignal,
    updateMarket, updatePosition,
    setWsConnected, updateBalance, updateDailyPnl,
  } = useTradingStore();

  const handleMessage = useCallback((event: MessageEvent) => {
    try {
      const msg = JSON.parse(event.data);

      switch (msg.type) {
        case 'candle':
          appendCandle(`${msg.symbol}:${msg.timeframe}`, {
            time: Math.floor(msg.data.timestamp / 1000),
            open: msg.data.open,
            high: msg.data.high,
            low: msg.data.low,
            close: msg.data.close,
            volume: msg.data.volume,
          });
          break;

        case 'ticker':
          updateMarket({
            symbol: msg.symbol,
            price: msg.data.last,
            change24h: msg.data.change_24h,
            change24hPct: msg.data.change_24h_pct,
            volume24h: msg.data.volume_24h,
            high24h: msg.data.high_24h,
            low24h: msg.data.low_24h,
            bid: msg.data.bid,
            ask: msg.data.ask,
          });
          break;

        case 'signal':
          addSignal({
            id: msg.id || `sig_${Date.now()}`,
            symbol: msg.symbol,
            direction: msg.data.direction,
            confidence: msg.data.confidence,
            strength: msg.data.strength,
            entry: msg.data.entry_price,
            stopLoss: msg.data.stop_loss,
            takeProfit1: msg.data.take_profit_1,
            takeProfit2: msg.data.take_profit_2,
            takeProfit3: msg.data.take_profit_3,
            riskReward: msg.data.risk_reward,
            timeframe: msg.data.timeframe,
            smcConfirmations: msg.data.smc_confirmations || [],
            indicatorConfirmations: msg.data.indicator_confirmations || [],
            volumeConfirmed: msg.data.volume_confirmed,
            htfConfirmed: msg.data.multi_tf_confirmed,
            reasoning: msg.data.reasoning,
            timestamp: Date.now(),
            cnnPattern: msg.data.cnn_pattern,
            cnnPatternConfidence: msg.data.cnn_pattern_confidence,
            sentiment: msg.data.sentiment_score,
          });
          break;

        case 'zones':
          setZones(msg.data || []);
          break;

        case 'portfolio':
          updateBalance(msg.data.balance);
          updateDailyPnl(msg.data.daily_pnl, msg.data.daily_pnl_pct);
          break;

        case 'position_update':
          updatePosition(msg.data.id, msg.data);
          break;

        default:
          break;
      }
    } catch (err) {
      console.warn('WS message parse error:', err);
    }
  }, [appendCandle, setZones, addSignal, updateMarket, updatePosition, updateBalance, updateDailyPnl]);

  const connect = useCallback(() => {
    if (!isMounted.current) return;
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    const ws = new WebSocket(`${WS_BASE}/ws/signals`);
    wsRef.current = ws;

    ws.onopen = () => {
      if (!isMounted.current) return;
      setWsConnected(true);
      reconnectDelay.current = RECONNECT_DELAY_MS;
      // Subscribe to active symbol
      ws.send(JSON.stringify({
        type: 'subscribe',
        symbol: activeSymbol,
        timeframe: activeTimeframe,
      }));
    };

    ws.onmessage = handleMessage;

    ws.onclose = () => {
      if (!isMounted.current) return;
      setWsConnected(false);
      // Exponential backoff reconnect
      reconnectTimer.current = setTimeout(() => {
        reconnectDelay.current = Math.min(
          reconnectDelay.current * 1.5,
          MAX_RECONNECT_DELAY_MS
        );
        connect();
      }, reconnectDelay.current);
    };

    ws.onerror = () => {
      ws.close();
    };
  }, [activeSymbol, activeTimeframe, handleMessage, setWsConnected]);

  // Reconnect when symbol/timeframe changes
  useEffect(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'subscribe',
        symbol: activeSymbol,
        timeframe: activeTimeframe,
      }));
    }
  }, [activeSymbol, activeTimeframe]);

  useEffect(() => {
    isMounted.current = true;
    connect();
    return () => {
      isMounted.current = false;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      wsRef.current?.close();
    };
  }, [connect]);

  return { ws: wsRef.current };
}

// Hook for REST API data fetching with SWR
export function useAPI() {
  const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

  const fetcher = async (url: string) => {
    const res = await fetch(`${API_BASE}${url}`);
    if (!res.ok) throw new Error(`API error ${res.status}`);
    return res.json();
  };

  return { fetcher, API_BASE };
}
