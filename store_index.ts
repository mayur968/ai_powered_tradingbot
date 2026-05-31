// src/store/index.ts
import { create } from 'zustand';
import { subscribeWithSelector } from 'zustand/middleware';

// ── Types ──────────────────────────────────────────────────────────────────

export type Direction = 'long' | 'short' | 'neutral';
export type SignalStrength = 'very_strong' | 'strong' | 'moderate' | 'weak';
export type TradeStatus = 'open' | 'closed' | 'pending';
export type TimeFrame = '1m' | '5m' | '15m' | '30m' | '1h' | '4h' | '1d' | '1w';

export interface Candle {
  time: number;       // Unix seconds
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Signal {
  id: string;
  symbol: string;
  direction: Direction;
  confidence: number;
  strength: SignalStrength;
  entry: number;
  stopLoss: number;
  takeProfit1: number;
  takeProfit2: number;
  takeProfit3: number;
  riskReward: number;
  timeframe: TimeFrame;
  smcConfirmations: string[];
  indicatorConfirmations: string[];
  volumeConfirmed: boolean;
  htfConfirmed: boolean;
  reasoning: string;
  timestamp: number;
  cnnPattern?: string;
  cnnPatternConfidence?: number;
  sentiment?: number;
}

export interface Zone {
  id: string;
  type: string;
  top: number;
  bottom: number;
  startBar: number;
  strength: number;
  mitigated: boolean;
  timeframe: TimeFrame;
}

export interface Position {
  id: string;
  symbol: string;
  direction: Direction;
  entryPrice: number;
  currentPrice: number;
  size: number;
  sizeUsd: number;
  stopLoss: number;
  takeProfit: number;
  unrealisedPnl: number;
  unrealisedPnlPct: number;
  openedAt: number;
  isPaper: boolean;
}

export interface ClosedTrade {
  id: string;
  symbol: string;
  direction: Direction;
  entryPrice: number;
  exitPrice: number;
  size: number;
  pnl: number;
  pnlPct: number;
  exitReason: 'tp' | 'sl' | 'manual' | 'trailing_sl';
  openedAt: number;
  closedAt: number;
  isPaper: boolean;
  rr: number;
}

export interface StrategyBlock {
  id: string;
  type: 'indicator' | 'smc' | 'filter' | 'condition';
  name: string;
  params: Record<string, number | string | boolean>;
  enabled: boolean;
}

export interface BacktestResult {
  totalTrades: number;
  winRate: number;
  profitFactor: number;
  totalReturnPct: number;
  maxDrawdownPct: number;
  sharpeRatio: number;
  equityCurve: { day: number; equity: number }[];
  trades: ClosedTrade[];
  mcMedian: number;
  mc5th: number;
  mc95th: number;
  ruinPct: number;
}

export interface MarketOverview {
  symbol: string;
  price: number;
  change24h: number;
  change24hPct: number;
  volume24h: number;
  high24h: number;
  low24h: number;
  bid: number;
  ask: number;
}

// ── Store ──────────────────────────────────────────────────────────────────

interface TradingStore {
  // Active chart
  activeSymbol: string;
  activeTimeframe: TimeFrame;
  setActiveSymbol: (s: string) => void;
  setActiveTimeframe: (tf: TimeFrame) => void;

  // Market data
  markets: Record<string, MarketOverview>;
  updateMarket: (m: MarketOverview) => void;

  // Candles (per symbol+tf key)
  candles: Record<string, Candle[]>;
  appendCandle: (key: string, c: Candle) => void;
  setCandles: (key: string, candles: Candle[]) => void;

  // SMC Zones
  zones: Zone[];
  setZones: (z: Zone[]) => void;

  // Signals
  signals: Signal[];
  selectedSignal: Signal | null;
  addSignal: (s: Signal) => void;
  setSelectedSignal: (s: Signal | null) => void;
  clearOldSignals: () => void;

  // Portfolio
  balance: number;
  dailyPnl: number;
  dailyPnlPct: number;
  totalPnl: number;
  isPaperMode: boolean;
  positions: Position[];
  closedTrades: ClosedTrade[];
  updateBalance: (b: number) => void;
  updateDailyPnl: (p: number, pct: number) => void;
  addPosition: (p: Position) => void;
  updatePosition: (id: string, updates: Partial<Position>) => void;
  closePosition: (id: string) => void;
  addClosedTrade: (t: ClosedTrade) => void;
  setIsPaperMode: (v: boolean) => void;

  // Strategy builder
  strategyBlocks: StrategyBlock[];
  addBlock: (b: StrategyBlock) => void;
  updateBlock: (id: string, updates: Partial<StrategyBlock>) => void;
  removeBlock: (id: string) => void;
  reorderBlocks: (blocks: StrategyBlock[]) => void;

  // Backtest
  backtestResult: BacktestResult | null;
  isBacktesting: boolean;
  setBacktestResult: (r: BacktestResult | null) => void;
  setIsBacktesting: (v: boolean) => void;

  // Sentiment
  sentiment: Record<string, number>;
  fearGreed: number;
  updateSentiment: (symbol: string, score: number) => void;
  setFearGreed: (v: number) => void;

  // Chart overlay toggles
  showFVG: boolean;
  showOrderBlocks: boolean;
  showLiquidity: boolean;
  showBOSCHOCH: boolean;
  showSupplyDemand: boolean;
  showEMA: boolean;
  showVWAP: boolean;
  showBollinger: boolean;
  toggleOverlay: (key: string) => void;

  // WebSocket
  wsConnected: boolean;
  setWsConnected: (v: boolean) => void;

  // UI
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (v: boolean) => void;
  activePage: string;
  setActivePage: (p: string) => void;

  // Emergency stop
  emergencyStop: boolean;
  triggerEmergencyStop: () => void;
}

export const useTradingStore = create<TradingStore>()(
  subscribeWithSelector((set, get) => ({
    // Chart
    activeSymbol: 'BTCUSDT',
    activeTimeframe: '1h',
    setActiveSymbol: (s) => set({ activeSymbol: s }),
    setActiveTimeframe: (tf) => set({ activeTimeframe: tf }),

    // Market data
    markets: {},
    updateMarket: (m) => set((s) => ({ markets: { ...s.markets, [m.symbol]: m } })),

    // Candles
    candles: {},
    appendCandle: (key, c) => set((s) => {
      const existing = s.candles[key] || [];
      const last = existing[existing.length - 1];
      if (last && last.time === c.time) {
        return { candles: { ...s.candles, [key]: [...existing.slice(0, -1), c] } };
      }
      const updated = [...existing, c].slice(-1000); // keep last 1000
      return { candles: { ...s.candles, [key]: updated } };
    }),
    setCandles: (key, candles) => set((s) => ({ candles: { ...s.candles, [key]: candles } })),

    // Zones
    zones: [],
    setZones: (z) => set({ zones: z }),

    // Signals
    signals: [],
    selectedSignal: null,
    addSignal: (s) => set((st) => ({ signals: [s, ...st.signals].slice(0, 50) })),
    setSelectedSignal: (s) => set({ selectedSignal: s }),
    clearOldSignals: () => set((s) => ({
      signals: s.signals.filter(sig => Date.now() - sig.timestamp < 24 * 60 * 60 * 1000)
    })),

    // Portfolio
    balance: 10000,
    dailyPnl: 0,
    dailyPnlPct: 0,
    totalPnl: 0,
    isPaperMode: true,
    positions: [],
    closedTrades: [],
    updateBalance: (b) => set({ balance: b }),
    updateDailyPnl: (p, pct) => set({ dailyPnl: p, dailyPnlPct: pct }),
    addPosition: (p) => set((s) => ({ positions: [...s.positions, p] })),
    updatePosition: (id, updates) => set((s) => ({
      positions: s.positions.map(p => p.id === id ? { ...p, ...updates } : p)
    })),
    closePosition: (id) => set((s) => ({ positions: s.positions.filter(p => p.id !== id) })),
    addClosedTrade: (t) => set((s) => ({ closedTrades: [t, ...s.closedTrades] })),
    setIsPaperMode: (v) => set({ isPaperMode: v }),

    // Strategy builder
    strategyBlocks: [
      { id: 'smc-1', type: 'smc', name: 'Order Block', params: { enabled: true }, enabled: true },
      { id: 'smc-2', type: 'smc', name: 'FVG Filter', params: { min_gap_pct: 0.05 }, enabled: true },
      { id: 'ind-1', type: 'indicator', name: 'RSI', params: { period: 14, min: 40, max: 70 }, enabled: true },
      { id: 'ind-2', type: 'indicator', name: 'EMA Cross', params: { fast: 20, slow: 50 }, enabled: true },
      { id: 'flt-1', type: 'filter', name: 'Volume Filter', params: { multiplier: 1.2 }, enabled: false },
      { id: 'flt-2', type: 'filter', name: 'HTF Alignment', params: { timeframe: '4h' }, enabled: true },
    ],
    addBlock: (b) => set((s) => ({ strategyBlocks: [...s.strategyBlocks, b] })),
    updateBlock: (id, updates) => set((s) => ({
      strategyBlocks: s.strategyBlocks.map(b => b.id === id ? { ...b, ...updates } : b)
    })),
    removeBlock: (id) => set((s) => ({ strategyBlocks: s.strategyBlocks.filter(b => b.id !== id) })),
    reorderBlocks: (blocks) => set({ strategyBlocks: blocks }),

    // Backtest
    backtestResult: null,
    isBacktesting: false,
    setBacktestResult: (r) => set({ backtestResult: r }),
    setIsBacktesting: (v) => set({ isBacktesting: v }),

    // Sentiment
    sentiment: {},
    fearGreed: 50,
    updateSentiment: (symbol, score) => set((s) => ({ sentiment: { ...s.sentiment, [symbol]: score } })),
    setFearGreed: (v) => set({ fearGreed: v }),

    // Chart overlays
    showFVG: true,
    showOrderBlocks: true,
    showLiquidity: true,
    showBOSCHOCH: true,
    showSupplyDemand: false,
    showEMA: true,
    showVWAP: true,
    showBollinger: false,
    toggleOverlay: (key) => set((s) => ({ [key]: !s[key as keyof TradingStore] } as any)),

    // WebSocket
    wsConnected: false,
    setWsConnected: (v) => set({ wsConnected: v }),

    // UI
    sidebarCollapsed: false,
    setSidebarCollapsed: (v) => set({ sidebarCollapsed: v }),
    activePage: 'chart',
    setActivePage: (p) => set({ activePage: p }),

    // Emergency
    emergencyStop: false,
    triggerEmergencyStop: () => {
      set({ emergencyStop: true });
      fetch('/api/trading/emergency-stop', { method: 'POST' });
    },
  }))
);
