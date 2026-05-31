// src/components/signals/SignalPanel.tsx
'use client';

import { useTradingStore, type Signal } from '@/store';
import { useState } from 'react';

const STRENGTH_COLOR: Record<string, string> = {
  very_strong: 'var(--green)',
  strong: '#4d9eff',
  moderate: 'var(--amber)',
  weak: 'var(--text-tertiary)',
};

function ConfidenceBar({ value, color }: { value: number; color: string }) {
  return (
    <div className="conf-bar" style={{ flex: 1 }}>
      <div className="conf-fill" style={{ width: `${value * 100}%`, background: color }} />
    </div>
  );
}

function SignalCard({ signal, selected, onSelect }: {
  signal: Signal;
  selected: boolean;
  onSelect: () => void;
}) {
  const isLong = signal.direction === 'long';
  const conf = Math.round(signal.confidence * 100);
  const confColor = STRENGTH_COLOR[signal.strength] || 'var(--amber)';
  const age = Math.floor((Date.now() - signal.timestamp) / 1000 / 60);

  return (
    <div
      onClick={onSelect}
      style={{
        background: selected ? 'var(--bg-raised)' : 'var(--bg-surface)',
        border: `1px solid ${selected ? 'rgba(245,166,35,0.3)' : 'var(--border-dim)'}`,
        borderRadius: 'var(--radius-md)',
        padding: '12px 14px',
        cursor: 'pointer',
        transition: 'all 0.15s',
        borderLeft: `3px solid ${isLong ? 'var(--green)' : 'var(--red)'}`,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span className={`badge ${isLong ? 'badge-long' : 'badge-short'}`}>
            {isLong ? '▲ LONG' : '▼ SHORT'}
          </span>
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--text-secondary)' }}>
            {signal.symbol.replace('USDT', '/USDT')}
          </span>
          <span style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>
            {signal.timeframe}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-tertiary)' }}>
            {age < 60 ? `${age}m ago` : `${Math.floor(age/60)}h ago`}
          </span>
        </div>
      </div>

      {/* Confidence bar */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-tertiary)', width: 60 }}>
          Confidence
        </span>
        <ConfidenceBar value={signal.confidence} color={confColor} />
        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color: confColor, fontWeight: 500, width: 34, textAlign: 'right' }}>
          {conf}%
        </span>
      </div>

      {/* Levels grid */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 1fr', gap: 8 }}>
        {[
          { label: 'Entry', value: signal.entry, color: 'var(--text-primary)' },
          { label: 'Stop', value: signal.stopLoss, color: 'var(--red)' },
          { label: 'TP1', value: signal.takeProfit1, color: 'var(--green)' },
          { label: 'R:R', value: `1:${signal.riskReward}`, color: confColor, raw: true },
        ].map(({ label, value, color, raw }) => (
          <div key={label}>
            <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 2 }}>{label}</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontSize: 12, color, fontWeight: 500 }}>
              {raw ? value : typeof value === 'number' ? value.toLocaleString('en-US', { minimumFractionDigits: 2 }) : value}
            </div>
          </div>
        ))}
      </div>

      {/* CNN pattern if detected */}
      {signal.cnnPattern && signal.cnnPattern !== 'no_pattern' && (
        <div style={{ marginTop: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>Pattern:</span>
          <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--purple)' }}>
            {signal.cnnPattern.replace(/_/g, ' ')}
          </span>
          {signal.cnnPatternConfidence && (
            <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>
              {Math.round(signal.cnnPatternConfidence * 100)}%
            </span>
          )}
        </div>
      )}
    </div>
  );
}

function SignalDetail({ signal }: { signal: Signal }) {
  const [executing, setExecuting] = useState(false);
  const { isPaperMode, addPosition } = useTradingStore();
  const isLong = signal.direction === 'long';

  const handleExecute = async () => {
    setExecuting(true);
    try {
      // Paper trade — add position locally
      await new Promise(r => setTimeout(r, 600)); // Simulate API
      addPosition({
        id: `pos_${Date.now()}`,
        symbol: signal.symbol,
        direction: signal.direction,
        entryPrice: signal.entry,
        currentPrice: signal.entry,
        size: 0.1,
        sizeUsd: signal.entry * 0.1,
        stopLoss: signal.stopLoss,
        takeProfit: signal.takeProfit2,
        unrealisedPnl: 0,
        unrealisedPnlPct: 0,
        openedAt: Date.now(),
        isPaper: isPaperMode,
      });
    } finally {
      setExecuting(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>

      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div>
          <div style={{ fontFamily: 'var(--font-display)', fontSize: 15, fontWeight: 500 }}>
            {signal.symbol.replace('USDT', '/USDT')} — {signal.direction.toUpperCase()}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginTop: 2 }}>
            {signal.timeframe} · {signal.strength.replace('_', ' ')}
          </div>
        </div>
        <span className={`badge ${isLong ? 'badge-long' : 'badge-short'}`} style={{ fontSize: 13, padding: '4px 12px' }}>
          {Math.round(signal.confidence * 100)}%
        </span>
      </div>

      {/* TP levels */}
      <div>
        <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.08em' }}>
          Targets
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {[
            { label: 'Entry price', value: signal.entry, color: 'var(--text-primary)', pct: null },
            { label: 'Stop loss', value: signal.stopLoss, color: 'var(--red)', pct: ((signal.stopLoss - signal.entry) / signal.entry * 100) },
            { label: 'Take profit 1 (1:1)', value: signal.takeProfit1, color: 'var(--green)', pct: ((signal.takeProfit1 - signal.entry) / signal.entry * 100) },
            { label: 'Take profit 2 (1:2)', value: signal.takeProfit2, color: 'var(--green)', pct: ((signal.takeProfit2 - signal.entry) / signal.entry * 100) },
            { label: 'Take profit 3 (1:3)', value: signal.takeProfit3, color: 'var(--green)', pct: ((signal.takeProfit3 - signal.entry) / signal.entry * 100) },
          ].map(({ label, value, color, pct }) => (
            <div key={label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '7px 10px', background: 'var(--bg-base)', borderRadius: 'var(--radius-sm)' }}>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{label}</span>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                {pct !== null && (
                  <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: pct >= 0 ? 'var(--green)' : 'var(--red)' }}>
                    {pct >= 0 ? '+' : ''}{pct.toFixed(2)}%
                  </span>
                )}
                <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13, color, fontWeight: 500 }}>
                  {value.toLocaleString('en-US', { minimumFractionDigits: 2 })}
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* SMC Confirmations */}
      {signal.smcConfirmations.length > 0 && (
        <div>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.08em' }}>
            SMC Confirmations
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            {signal.smcConfirmations.map((r, i) => (
              <div key={i} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                <span style={{ color: 'var(--green)', fontSize: 10, marginTop: 3, flexShrink: 0 }}>●</span>
                <span style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.4 }}>{r}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Indicator Confirmations */}
      {signal.indicatorConfirmations.length > 0 && (
        <div>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '0.08em' }}>
            Indicator Signals
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {signal.indicatorConfirmations.map((r, i) => (
              <span key={i} style={{
                fontSize: 11, padding: '3px 8px', borderRadius: 4,
                background: 'var(--blue-dim)', color: 'var(--blue)',
                border: '1px solid rgba(77,158,255,0.2)',
                fontFamily: 'var(--font-mono)',
              }}>{r}</span>
            ))}
          </div>
        </div>
      )}

      {/* Flags */}
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', padding: '3px 8px', borderRadius: 4, background: signal.volumeConfirmed ? 'var(--green-dim)' : 'var(--bg-raised)', color: signal.volumeConfirmed ? 'var(--green)' : 'var(--text-tertiary)', border: `1px solid ${signal.volumeConfirmed ? 'rgba(0,217,146,0.2)' : 'var(--border-dim)'}` }}>
          VOL {signal.volumeConfirmed ? '✓' : '✗'}
        </span>
        <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', padding: '3px 8px', borderRadius: 4, background: signal.htfConfirmed ? 'var(--green-dim)' : 'var(--bg-raised)', color: signal.htfConfirmed ? 'var(--green)' : 'var(--text-tertiary)', border: `1px solid ${signal.htfConfirmed ? 'rgba(0,217,146,0.2)' : 'var(--border-dim)'}` }}>
          HTF {signal.htfConfirmed ? '✓' : '✗'}
        </span>
        {signal.sentiment !== undefined && (
          <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', padding: '3px 8px', borderRadius: 4, background: 'var(--purple-dim)', color: 'var(--purple)', border: '1px solid rgba(167,139,250,0.2)' }}>
            SENT {signal.sentiment >= 0 ? '+' : ''}{(signal.sentiment * 100).toFixed(0)}
          </span>
        )}
      </div>

      {/* Risk warning */}
      <div style={{ padding: '10px 12px', background: 'rgba(245,166,35,0.06)', borderRadius: 'var(--radius-md)', border: '1px solid rgba(245,166,35,0.15)', fontSize: 11, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
        ⚠ {isPaperMode ? 'Paper trade — simulated execution, no real funds.' : 'Live trading — real funds at risk. Verify levels before executing.'}
      </div>

      {/* Execute button */}
      <button
        onClick={handleExecute}
        disabled={executing}
        className="btn btn-primary"
        style={{ width: '100%', justifyContent: 'center', fontSize: 13, padding: '10px' }}
      >
        {executing ? 'Executing…' : `${isPaperMode ? '▸ Paper Trade' : '▸ Execute Live Trade'} — ${isLong ? 'BUY' : 'SELL'} ${signal.symbol}`}
      </button>
    </div>
  );
}

export default function SignalPanel() {
  const { signals, selectedSignal, setSelectedSignal } = useTradingStore();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>

      {/* Header */}
      <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-dim)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexShrink: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <div className="live-dot" />
          <span style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 500 }}>AI Signals</span>
          {signals.length > 0 && (
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, background: 'var(--bg-raised)', color: 'var(--text-secondary)', padding: '1px 6px', borderRadius: 99 }}>
              {signals.length}
            </span>
          )}
        </div>
      </div>

      <div style={{ flex: 1, overflow: 'auto', display: 'flex', flexDirection: 'column', gap: 0 }}>
        {signals.length === 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: 200, gap: 8 }}>
            <div style={{ fontSize: 28, opacity: 0.2 }}>◎</div>
            <div style={{ fontSize: 13, color: 'var(--text-tertiary)' }}>Scanning for setups…</div>
          </div>
        ) : (
          <>
            {/* Signal list */}
            <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8, borderBottom: selectedSignal ? '1px solid var(--border-dim)' : undefined }}>
              {signals.map(s => (
                <SignalCard
                  key={s.id}
                  signal={s}
                  selected={selectedSignal?.id === s.id}
                  onSelect={() => setSelectedSignal(selectedSignal?.id === s.id ? null : s)}
                />
              ))}
            </div>

            {/* Detail panel */}
            {selectedSignal && (
              <div style={{ padding: 16 }}>
                <SignalDetail signal={selectedSignal} />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
