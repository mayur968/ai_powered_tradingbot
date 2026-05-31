// src/components/layout/Sidebar.tsx
'use client';

import { useTradingStore } from '@/store';

const NAV_ITEMS = [
  { id: 'chart',     icon: '◈', label: 'Chart' },
  { id: 'signals',   icon: '◎', label: 'Signals' },
  { id: 'portfolio', icon: '▦', label: 'Portfolio' },
  { id: 'strategy',  icon: '⬡', label: 'Strategy' },
  { id: 'backtest',  icon: '◷', label: 'Backtest' },
  { id: 'sentiment', icon: '◉', label: 'Sentiment' },
  { id: 'journal',   icon: '☰', label: 'Journal' },
  { id: 'settings',  icon: '◌', label: 'Settings' },
];

const WATCHLIST = [
  { symbol: 'BTC/USDT', change: +3.12 },
  { symbol: 'ETH/USDT', change: -1.45 },
  { symbol: 'SOL/USDT', change: +5.67 },
  { symbol: 'BNB/USDT', change: +0.88 },
  { symbol: 'AVAX/USDT', change: -2.11 },
  { symbol: 'ARB/USDT', change: +7.34 },
];

export default function Sidebar() {
  const { activePage, setActivePage, sidebarCollapsed, setSidebarCollapsed,
          activeSymbol, setActiveSymbol, markets, wsConnected } = useTradingStore();

  return (
    <aside style={{
      width: sidebarCollapsed ? 52 : 200,
      height: '100vh',
      background: 'var(--bg-base)',
      borderRight: '1px solid var(--border-dim)',
      display: 'flex',
      flexDirection: 'column',
      transition: 'width 0.2s ease',
      flexShrink: 0,
      overflow: 'hidden',
    }}>

      {/* Logo */}
      <div style={{
        height: 'var(--topbar-h)',
        display: 'flex',
        alignItems: 'center',
        gap: 10,
        padding: '0 14px',
        borderBottom: '1px solid var(--border-dim)',
        flexShrink: 0,
      }}>
        <div style={{
          width: 24, height: 24,
          background: 'var(--amber)',
          borderRadius: 6,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: 13, fontWeight: 600, color: '#000',
          flexShrink: 0,
        }}>Δ</div>
        {!sidebarCollapsed && (
          <span style={{ fontFamily: 'var(--font-display)', fontWeight: 500, fontSize: 14, color: 'var(--text-primary)', whiteSpace: 'nowrap' }}>
            AlphaBot
          </span>
        )}
        <button
          onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
          style={{
            marginLeft: 'auto', background: 'none', border: 'none',
            color: 'var(--text-tertiary)', cursor: 'pointer', fontSize: 14, flexShrink: 0,
          }}
        >
          {sidebarCollapsed ? '›' : '‹'}
        </button>
      </div>

      {/* Nav */}
      <nav style={{ padding: '8px 0', flexShrink: 0 }}>
        {NAV_ITEMS.map(item => (
          <button
            key={item.id}
            onClick={() => setActivePage(item.id)}
            title={sidebarCollapsed ? item.label : undefined}
            style={{
              width: '100%',
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              padding: '9px 14px',
              border: 'none',
              background: activePage === item.id ? 'var(--bg-surface)' : 'transparent',
              borderLeft: `2px solid ${activePage === item.id ? 'var(--amber)' : 'transparent'}`,
              color: activePage === item.id ? 'var(--text-primary)' : 'var(--text-tertiary)',
              cursor: 'pointer',
              fontSize: 13,
              fontFamily: 'var(--font-body)',
              fontWeight: activePage === item.id ? 500 : 400,
              transition: 'all 0.12s',
              textAlign: 'left',
              whiteSpace: 'nowrap',
            }}
          >
            <span style={{ fontSize: 15, flexShrink: 0 }}>{item.icon}</span>
            {!sidebarCollapsed && item.label}
          </button>
        ))}
      </nav>

      {/* Watchlist */}
      {!sidebarCollapsed && (
        <div style={{ flex: 1, overflow: 'auto', padding: '0 0 8px' }}>
          <div style={{
            fontSize: 10, fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)',
            letterSpacing: '0.08em', padding: '10px 14px 4px', textTransform: 'uppercase',
          }}>Watchlist</div>
          {WATCHLIST.map(w => {
            const mkt = markets[w.symbol.replace('/', '')];
            const price = mkt?.price;
            const change = mkt?.change24hPct ?? w.change;
            const isUp = change >= 0;
            const isActive = activeSymbol === w.symbol.replace('/', '');
            return (
              <button
                key={w.symbol}
                onClick={() => setActiveSymbol(w.symbol.replace('/', ''))}
                style={{
                  width: '100%',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '6px 14px',
                  border: 'none',
                  background: isActive ? 'var(--bg-surface)' : 'transparent',
                  cursor: 'pointer',
                  transition: 'background 0.1s',
                }}
              >
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: isActive ? 'var(--text-primary)' : 'var(--text-secondary)' }}>
                  {w.symbol.replace('/USDT', '')}
                  <span style={{ color: 'var(--text-tertiary)', fontSize: 10 }}>/USDT</span>
                </span>
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: isUp ? 'var(--green)' : 'var(--red)' }}>
                  {isUp ? '+' : ''}{change.toFixed(2)}%
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Connection status */}
      <div style={{
        padding: '10px 14px',
        borderTop: '1px solid var(--border-dim)',
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        flexShrink: 0,
      }}>
        <div className={wsConnected ? 'live-dot' : undefined} style={!wsConnected ? {
          width: 7, height: 7, borderRadius: '50%', background: 'var(--text-tertiary)', flexShrink: 0,
        } : { flexShrink: 0 }} />
        {!sidebarCollapsed && (
          <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: wsConnected ? 'var(--green)' : 'var(--text-tertiary)' }}>
            {wsConnected ? 'Live' : 'Offline'}
          </span>
        )}
      </div>
    </aside>
  );
}
