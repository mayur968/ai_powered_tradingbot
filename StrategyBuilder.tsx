// src/components/strategy/StrategyBuilder.tsx
'use client';

import { useState } from 'react';
import { useTradingStore, type StrategyBlock } from '@/store';

const AVAILABLE_BLOCKS: Omit<StrategyBlock, 'id' | 'enabled'>[] = [
  { type: 'smc', name: 'Order Block', params: { confirmed: true } },
  { type: 'smc', name: 'Fair Value Gap', params: { min_gap_pct: 0.05 } },
  { type: 'smc', name: 'BOS Confirmation', params: { timeframe: '1h' } },
  { type: 'smc', name: 'Liquidity Sweep', params: {} },
  { type: 'indicator', name: 'RSI', params: { period: 14, min: 40, max: 70 } },
  { type: 'indicator', name: 'MACD', params: { fast: 12, slow: 26, signal: 9 } },
  { type: 'indicator', name: 'EMA Cross', params: { fast: 20, slow: 50 } },
  { type: 'indicator', name: 'VWAP', params: { side: 'above' } },
  { type: 'indicator', name: 'Bollinger Bands', params: { period: 20, std: 2 } },
  { type: 'indicator', name: 'ATR Filter', params: { period: 14, min_atr_pct: 0.5 } },
  { type: 'filter', name: 'Volume Filter', params: { multiplier: 1.2 } },
  { type: 'filter', name: 'HTF Alignment', params: { timeframe: '4h' } },
  { type: 'filter', name: 'Session Filter', params: { london: true, newyork: true, asia: false } },
  { type: 'filter', name: 'Min Confidence', params: { threshold: 0.65 } },
  { type: 'condition', name: 'Min R:R', params: { ratio: 2.0 } },
  { type: 'condition', name: 'Max Spread', params: { max_pct: 0.05 } },
];

const TYPE_COLORS: Record<string, { bg: string; border: string; text: string }> = {
  smc:       { bg: 'rgba(0,217,146,0.08)',  border: 'rgba(0,217,146,0.3)',  text: 'var(--green)' },
  indicator: { bg: 'rgba(77,158,255,0.08)', border: 'rgba(77,158,255,0.3)', text: 'var(--blue)' },
  filter:    { bg: 'rgba(245,166,35,0.08)', border: 'rgba(245,166,35,0.3)', text: 'var(--amber)' },
  condition: { bg: 'rgba(167,139,250,0.08)',border: 'rgba(167,139,250,0.3)',text: 'var(--purple)' },
};

function ParamEditor({ params, onChange }: {
  params: Record<string, any>;
  onChange: (key: string, val: any) => void;
}) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 }}>
      {Object.entries(params).map(([key, val]) => (
        <div key={key} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <label style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>
            {key.replace(/_/g, ' ')}
          </label>
          {typeof val === 'boolean' ? (
            <input
              type="checkbox"
              checked={val}
              onChange={e => onChange(key, e.target.checked)}
              style={{ accentColor: 'var(--amber)' }}
            />
          ) : typeof val === 'number' ? (
            <input
              type="number"
              value={val}
              step={key.includes('pct') || key.includes('ratio') || key.includes('threshold') || key.includes('multiplier') ? 0.01 : 1}
              onChange={e => onChange(key, parseFloat(e.target.value))}
              className="input"
              style={{ width: 72, padding: '3px 6px', fontSize: 11 }}
            />
          ) : (
            <input
              type="text"
              value={val}
              onChange={e => onChange(key, e.target.value)}
              className="input"
              style={{ width: 72, padding: '3px 6px', fontSize: 11 }}
            />
          )}
        </div>
      ))}
    </div>
  );
}

function BlockCard({ block, onToggle, onUpdate, onRemove }: {
  block: StrategyBlock;
  onToggle: () => void;
  onUpdate: (key: string, val: any) => void;
  onRemove: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const colors = TYPE_COLORS[block.type];

  return (
    <div style={{
      background: block.enabled ? 'var(--bg-surface)' : 'var(--bg-base)',
      border: `1px solid ${block.enabled ? colors.border : 'var(--border-dim)'}`,
      borderLeft: `3px solid ${block.enabled ? colors.text : 'var(--border-soft)'}`,
      borderRadius: 'var(--radius-md)',
      overflow: 'hidden',
      opacity: block.enabled ? 1 : 0.5,
      transition: 'all 0.15s',
    }}>
      <div
        style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', cursor: 'pointer' }}
        onClick={() => setExpanded(!expanded)}
      >
        <span style={{ fontSize: 12, color: 'var(--text-tertiary)', cursor: 'grab' }}>⠿</span>
        <span style={{
          fontSize: 10, fontFamily: 'var(--font-mono)', padding: '1px 6px',
          borderRadius: 99, background: colors.bg, color: colors.text, border: `1px solid ${colors.border}`,
          flexShrink: 0,
        }}>
          {block.type}
        </span>
        <span style={{ fontSize: 13, fontWeight: 500, flex: 1 }}>{block.name}</span>
        <button
          onClick={e => { e.stopPropagation(); onToggle(); }}
          style={{
            width: 28, height: 16, borderRadius: 8, border: 'none', cursor: 'pointer',
            background: block.enabled ? 'var(--green)' : 'var(--bg-hover)',
            position: 'relative', flexShrink: 0, transition: 'background 0.15s',
          }}
        >
          <div style={{
            width: 12, height: 12, borderRadius: 6, background: '#fff',
            position: 'absolute', top: 2,
            left: block.enabled ? 14 : 2,
            transition: 'left 0.15s',
          }} />
        </button>
        <button
          onClick={e => { e.stopPropagation(); onRemove(); }}
          style={{ background: 'none', border: 'none', color: 'var(--text-tertiary)', cursor: 'pointer', fontSize: 14, padding: '0 2px' }}
        >×</button>
        <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>{expanded ? '▲' : '▼'}</span>
      </div>
      {expanded && Object.keys(block.params).length > 0 && (
        <div style={{ padding: '0 12px 12px', borderTop: '1px solid var(--border-dim)' }}>
          <ParamEditor params={block.params} onChange={onUpdate} />
        </div>
      )}
    </div>
  );
}

export default function StrategyBuilder() {
  const { strategyBlocks, addBlock, updateBlock, removeBlock, toggleOverlay,
          setIsBacktesting, isBacktesting, backtestResult } = useTradingStore();
  const [showLibrary, setShowLibrary] = useState(false);
  const [strategyName, setStrategyName] = useState('My SMC Strategy');

  const runBacktest = async () => {
    setIsBacktesting(true);
    try {
      await new Promise(r => setTimeout(r, 2500)); // Simulate backtest
      // In production: POST /api/backtest with strategyBlocks config
      useTradingStore.getState().setBacktestResult({
        totalTrades: 147,
        winRate: 0.641,
        profitFactor: 1.84,
        totalReturnPct: 34.2,
        maxDrawdownPct: 8.7,
        sharpeRatio: 1.92,
        equityCurve: Array.from({ length: 60 }, (_, i) => ({
          day: i + 1,
          equity: 10000 * (1 + (Math.sin(i * 0.2) * 0.05 + i * 0.006)),
        })),
        trades: [],
        mcMedian: 28.4,
        mc5th: -4.2,
        mc95th: 67.1,
        ruinPct: 0.8,
      });
    } finally {
      setIsBacktesting(false);
    }
  };

  const enabledCount = strategyBlocks.filter(b => b.enabled).length;

  return (
    <div style={{ display: 'flex', height: '100%', overflow: 'hidden' }}>

      {/* Builder panel */}
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', borderRight: '1px solid var(--border-dim)' }}>

        {/* Header */}
        <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-dim)', flexShrink: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
            <input
              className="input"
              value={strategyName}
              onChange={e => setStrategyName(e.target.value)}
              style={{ flex: 1, fontFamily: 'var(--font-display)', fontSize: 14, fontWeight: 500, padding: '6px 10px' }}
            />
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-tertiary)', whiteSpace: 'nowrap' }}>
              {enabledCount} of {strategyBlocks.length} active
            </span>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-ghost btn-sm" onClick={() => setShowLibrary(!showLibrary)}>
              + Add block
            </button>
            <button
              className="btn btn-primary btn-sm"
              onClick={runBacktest}
              disabled={isBacktesting || enabledCount === 0}
              style={{ marginLeft: 'auto' }}
            >
              {isBacktesting ? '◷ Running…' : '▸ Backtest'}
            </button>
          </div>
        </div>

        {/* Block list */}
        <div style={{ flex: 1, overflow: 'auto', padding: 12, display: 'flex', flexDirection: 'column', gap: 6 }}>
          {strategyBlocks.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '40px 0', color: 'var(--text-tertiary)', fontSize: 13 }}>
              Add blocks from the library to build your strategy
            </div>
          ) : (
            strategyBlocks.map(block => (
              <BlockCard
                key={block.id}
                block={block}
                onToggle={() => updateBlock(block.id, { enabled: !block.enabled })}
                onUpdate={(key, val) => updateBlock(block.id, { params: { ...block.params, [key]: val } })}
                onRemove={() => removeBlock(block.id)}
              />
            ))
          )}
        </div>

        {/* Block library drawer */}
        {showLibrary && (
          <div style={{ borderTop: '1px solid var(--border-dim)', padding: 12, maxHeight: 220, overflow: 'auto', flexShrink: 0 }}>
            <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.08em' }}>
              Block library
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: 6 }}>
              {AVAILABLE_BLOCKS.map((template, i) => {
                const colors = TYPE_COLORS[template.type];
                return (
                  <button
                    key={i}
                    onClick={() => {
                      addBlock({ ...template, id: `${template.type}_${Date.now()}`, enabled: true });
                      setShowLibrary(false);
                    }}
                    style={{
                      padding: '8px 10px',
                      background: colors.bg,
                      border: `1px solid ${colors.border}`,
                      borderRadius: 'var(--radius-sm)',
                      color: colors.text,
                      fontFamily: 'var(--font-body)',
                      fontSize: 12,
                      cursor: 'pointer',
                      textAlign: 'left',
                      transition: 'all 0.1s',
                    }}
                  >
                    {template.name}
                    <div style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2, fontFamily: 'var(--font-mono)' }}>
                      {template.type}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Backtest results */}
      {backtestResult && (
        <div style={{ width: 280, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
          <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-dim)', flexShrink: 0 }}>
            <span style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 500 }}>Backtest Results</span>
          </div>
          <div style={{ flex: 1, overflow: 'auto', padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>

            {/* Equity curve mini chart */}
            <div style={{ background: 'var(--bg-base)', borderRadius: 'var(--radius-md)', padding: '10px', height: 100, position: 'relative', overflow: 'hidden' }}>
              <svg width="100%" height="100%" viewBox="0 0 240 80" preserveAspectRatio="none">
                {(() => {
                  const data = backtestResult.equityCurve;
                  const min = Math.min(...data.map(d => d.equity));
                  const max = Math.max(...data.map(d => d.equity));
                  const range = max - min || 1;
                  const points = data.map((d, i) => {
                    const x = (i / (data.length - 1)) * 240;
                    const y = 80 - ((d.equity - min) / range) * 70;
                    return `${x},${y}`;
                  }).join(' ');
                  const lastY = 80 - ((data[data.length-1].equity - min) / range) * 70;
                  const isUp = data[data.length-1].equity > data[0].equity;
                  const color = isUp ? '#00d992' : '#ff4d6a';
                  return (
                    <>
                      <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" />
                      <line x1="0" y1="80" x2="0" y2="80" stroke="transparent" />
                    </>
                  );
                })()}
              </svg>
            </div>

            {/* Metrics */}
            {[
              { label: 'Total return', value: `${backtestResult.totalReturnPct >= 0 ? '+' : ''}${backtestResult.totalReturnPct.toFixed(1)}%`, positive: backtestResult.totalReturnPct >= 0 },
              { label: 'Win rate', value: `${(backtestResult.winRate * 100).toFixed(1)}%`, neutral: true },
              { label: 'Profit factor', value: backtestResult.profitFactor.toFixed(2), neutral: true },
              { label: 'Max drawdown', value: `${backtestResult.maxDrawdownPct.toFixed(1)}%`, positive: false },
              { label: 'Sharpe ratio', value: backtestResult.sharpeRatio.toFixed(2), neutral: true },
              { label: 'Total trades', value: backtestResult.totalTrades.toString(), neutral: true },
              { label: 'MC median', value: `${backtestResult.mcMedian >= 0 ? '+' : ''}${backtestResult.mcMedian.toFixed(1)}%`, positive: backtestResult.mcMedian >= 0 },
              { label: 'MC 5th pct', value: `${backtestResult.mc5th.toFixed(1)}%`, positive: backtestResult.mc5th >= 0 },
              { label: 'Ruin probability', value: `${backtestResult.ruinPct.toFixed(1)}%`, positive: false },
            ].map(({ label, value, positive, neutral }) => (
              <div key={label} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 0', borderBottom: '1px solid var(--border-dim)' }}>
                <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{label}</span>
                <span style={{
                  fontFamily: 'var(--font-mono)', fontSize: 13, fontWeight: 500,
                  color: neutral ? 'var(--text-primary)' : positive ? 'var(--green)' : 'var(--red)',
                }}>{value}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
