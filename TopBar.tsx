// src/components/layout/TopBar.tsx
'use client';

import { useTradingStore, type TimeFrame } from '@/store';

const TIMEFRAMES: TimeFrame[] = ['1m', '5m', '15m', '30m', '1h', '4h', '1d', '1w'];
const SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'AVAXUSDT', 'ARBUSDT', 'XRPUSDT'];

const OVERLAYS = [
  { key: 'showFVG',         label: 'FVG',    color: 'var(--green)' },
  { key: 'showOrderBlocks', label: 'OB',     color: 'var(--green)' },
  { key: 'showLiquidity',   label: 'LIQ',    color: 'var(--amber)' },
  { key: 'showBOSCHOCH',   label: 'BOS',    color: 'var(--blue)' },
  { key: 'showSupplyDemand',label: 'S/D',    color: 'var(--red)' },
  { key: 'showEMA',         label: 'EMA',    color: 'var(--green)' },
  { key: 'showVWAP',        label: 'VWAP',   color: 'var(--purple)' },
  { key: 'showBollinger',   label: 'BB',     color: 'var(--blue)' },
];

export default function TopBar() {
  const store = useTradingStore();
  const {
    activeSymbol, setActiveSymbol,
    activeTimeframe, setActiveTimeframe,
    markets, isPaperMode, setIsPaperMode,
    toggleOverlay, triggerEmergencyStop, emergencyStop,
    balance, dailyPnl, dailyPnlPct,
  } = store;

  const mkt = markets[activeSymbol];
  const price = mkt?.price ?? 0;
  const change = mkt?.change24hPct ?? 0;

  return (
    <header style={{
      height: 'var(--topbar-h)',
      background: 'var(--bg-base)',
      borderBottom: '1px solid var(--border-dim)',
      display: 'flex',
      alignItems: 'center',
      gap: 0,
      flexShrink: 0,
      overflow: 'hidden',
    }}>

      {/* Symbol selector */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 0, padding: '0 12px', borderRight: '1px solid var(--border-dim)' }}>
        <select
          className="select"
          value={activeSymbol}
          onChange={e => setActiveSymbol(e.target.value)}
          style={{ fontSize: 13, fontWeight: 500, color: 'var(--text-primary)', padding: '5px 8px' }}
        >
          {SYMBOLS.map(s => <option key={s} value={s}>{s.replace('USDT', '/USDT')}</option>)}
        </select>
      </div>

      {/* Live price */}
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, padding: '0 16px', borderRight: '1px solid var(--border-dim)' }}>
        <span style={{
          fontFamily: 'var(--font-mono)', fontSize: 18, fontWeight: 500,
          color: change >= 0 ? 'var(--green)' : 'var(--red)',
          letterSpacing: '-0.02em',
        }}>
          {price > 0 ? price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—'}
        </span>
        <span style={{
          fontFamily: 'var(--font-mono)', fontSize: 12,
          color: change >= 0 ? 'var(--green)' : 'var(--red)',
        }}>
          {change >= 0 ? '+' : ''}{change.toFixed(2)}%
        </span>
        {mkt && (
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-tertiary)' }}>
            H: {mkt.high24h?.toFixed(2)}  L: {mkt.low24h?.toFixed(2)}
          </span>
        )}
      </div>

      {/* Timeframes */}
      <div style={{ display: 'flex', gap: 0, padding: '0 8px', borderRight: '1px solid var(--border-dim)' }}>
        {TIMEFRAMES.map(tf => (
          <button
            key={tf}
            onClick={() => setActiveTimeframe(tf)}
            style={{
              padding: '5px 8px',
              border: 'none',
              background: activeTimeframe === tf ? 'var(--bg-raised)' : 'transparent',
              color: activeTimeframe === tf ? 'var(--amber)' : 'var(--text-tertiary)',
              fontFamily: 'var(--font-mono)',
              fontSize: 12,
              cursor: 'pointer',
              borderRadius: 4,
              transition: 'all 0.1s',
              fontWeight: activeTimeframe === tf ? 500 : 400,
            }}
          >
            {tf}
          </button>
        ))}
      </div>

      {/* SMC / Indicator overlays */}
      <div style={{ display: 'flex', gap: 4, padding: '0 12px', borderRight: '1px solid var(--border-dim)', overflow: 'auto' }}>
        {OVERLAYS.map(ov => {
          const active = store[ov.key as keyof typeof store] as boolean;
          return (
            <button
              key={ov.key}
              onClick={() => toggleOverlay(ov.key)}
              style={{
                padding: '3px 8px',
                border: `1px solid ${active ? ov.color : 'var(--border-dim)'}`,
                borderRadius: 4,
                background: active ? `${ov.color}18` : 'transparent',
                color: active ? ov.color : 'var(--text-tertiary)',
                fontFamily: 'var(--font-mono)',
                fontSize: 10,
                cursor: 'pointer',
                transition: 'all 0.12s',
                fontWeight: 500,
                letterSpacing: '0.04em',
                whiteSpace: 'nowrap',
              }}
            >
              {ov.label}
            </button>
          );
        })}
      </div>

      {/* Account stats */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, padding: '0 16px', marginLeft: 'auto', borderLeft: '1px solid var(--border-dim)' }}>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 1 }}>Balance</div>
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 500 }}>
            ${balance.toLocaleString('en-US', { minimumFractionDigits: 2 })}
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 1 }}>Today</div>
          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 500, color: dailyPnl >= 0 ? 'var(--green)' : 'var(--red)' }}>
            {dailyPnl >= 0 ? '+' : ''}${dailyPnl.toFixed(2)}
            <span style={{ fontSize: 10, marginLeft: 4 }}>({dailyPnlPct >= 0 ? '+' : ''}{dailyPnlPct.toFixed(2)}%)</span>
          </div>
        </div>

        {/* Paper / Live toggle */}
        <button
          onClick={() => {
            if (!isPaperMode) {
              if (!confirm('Switch to PAPER trading? This will not affect live orders.')) return;
            } else {
              if (!confirm('Switch to LIVE trading? Real funds will be used. Are you sure?')) return;
            }
            setIsPaperMode(!isPaperMode);
          }}
          className={`badge ${isPaperMode ? 'badge-paper' : 'badge-live'}`}
          style={{ cursor: 'pointer', border: 'none', fontSize: 11 }}
        >
          {isPaperMode ? '⬡ PAPER' : '⬟ LIVE'}
        </button>

        {/* Emergency stop */}
        <button
          onClick={() => {
            if (confirm('EMERGENCY STOP: Cancel all orders and halt trading?')) {
              triggerEmergencyStop();
            }
          }}
          disabled={emergencyStop}
          style={{
            padding: '5px 10px',
            border: '1px solid rgba(255,77,106,0.4)',
            borderRadius: 4,
            background: emergencyStop ? 'rgba(255,77,106,0.2)' : 'transparent',
            color: 'var(--red)',
            fontFamily: 'var(--font-mono)',
            fontSize: 11,
            cursor: emergencyStop ? 'default' : 'pointer',
            fontWeight: 500,
            letterSpacing: '0.04em',
            transition: 'all 0.12s',
          }}
        >
          {emergencyStop ? '■ STOPPED' : '■ STOP'}
        </button>
      </div>
    </header>
  );
}
