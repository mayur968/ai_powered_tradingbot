// src/components/portfolio/PortfolioView.tsx
'use client';

import { useTradingStore } from '@/store';
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar, Cell } from 'recharts';

const MOCK_EQUITY = Array.from({ length: 60 }, (_, i) => {
  const trend = i * 52;
  const noise = Math.sin(i * 0.4) * 380 + Math.sin(i * 0.15) * 220;
  return { day: i + 1, equity: 10000 + trend + noise };
});

const MOCK_MONTHLY = [
  { month: 'Dec', pnl: 340, pct: 3.4 },
  { month: 'Jan', pnl: -120, pct: -1.2 },
  { month: 'Feb', pnl: 580, pct: 5.8 },
  { month: 'Mar', pnl: 210, pct: 2.1 },
  { month: 'Apr', pnl: -85, pct: -0.85 },
  { month: 'May', pnl: 460, pct: 4.6 },
];

function StatCard({ label, value, sub, color }: {
  label: string; value: string; sub?: string; color?: string;
}) {
  return (
    <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)', borderRadius: 'var(--radius-md)', padding: '14px 16px' }}>
      <div style={{ fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginBottom: 6, textTransform: 'uppercase', letterSpacing: '0.06em' }}>
        {label}
      </div>
      <div className="stat-val" style={{ color: color || 'var(--text-primary)' }}>{value}</div>
      {sub && <div style={{ fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', marginTop: 4 }}>{sub}</div>}
    </div>
  );
}

const CustomTooltip = ({ active, payload }: any) => {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div style={{ background: 'var(--bg-overlay)', border: '1px solid var(--border-soft)', borderRadius: 6, padding: '8px 12px', fontSize: 12 }}>
      <div style={{ color: 'var(--text-secondary)', marginBottom: 4 }}>Day {d.day}</div>
      <div style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)', fontWeight: 500 }}>
        ${d.equity.toLocaleString('en-US', { minimumFractionDigits: 2 })}
      </div>
    </div>
  );
};

export default function PortfolioView() {
  const { positions, closedTrades, balance, dailyPnl, dailyPnlPct, isPaperMode } = useTradingStore();

  const totalPnl = MOCK_EQUITY[MOCK_EQUITY.length - 1].equity - 10000;
  const totalPnlPct = totalPnl / 10000 * 100;
  const winRate = 0.641;
  const profitFactor = 1.84;

  return (
    <div style={{ height: '100%', overflow: 'auto', padding: 16, display: 'flex', flexDirection: 'column', gap: 16 }}>

      {/* Stats row */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(6, 1fr)', gap: 10 }}>
        <StatCard label="Balance" value={`$${balance.toLocaleString('en-US', { minimumFractionDigits: 2 })}`} sub={isPaperMode ? 'Paper account' : 'Live account'} />
        <StatCard
          label="Total P&L"
          value={`${totalPnl >= 0 ? '+' : ''}$${totalPnl.toFixed(2)}`}
          sub={`${totalPnlPct >= 0 ? '+' : ''}${totalPnlPct.toFixed(2)}%`}
          color={totalPnl >= 0 ? 'var(--green)' : 'var(--red)'}
        />
        <StatCard
          label="Today P&L"
          value={`${dailyPnl >= 0 ? '+' : ''}$${dailyPnl.toFixed(2)}`}
          sub={`${dailyPnlPct >= 0 ? '+' : ''}${dailyPnlPct.toFixed(2)}%`}
          color={dailyPnl >= 0 ? 'var(--green)' : 'var(--red)'}
        />
        <StatCard label="Win rate" value={`${(winRate * 100).toFixed(1)}%`} sub="147 trades" />
        <StatCard label="Profit factor" value={profitFactor.toFixed(2)} sub="Gross W / Gross L" />
        <StatCard label="Open positions" value={positions.length.toString()} sub={`${positions.length} active`} />
      </div>

      {/* Equity curve */}
      <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)', borderRadius: 'var(--radius-lg)', padding: '16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
          <span style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 500 }}>Equity curve (60 days)</span>
          <div style={{ display: 'flex', gap: 6 }}>
            {['1W', '1M', '3M', 'All'].map(tf => (
              <button key={tf} className="btn btn-ghost btn-sm" style={{ padding: '3px 8px', fontSize: 11 }}>{tf}</button>
            ))}
          </div>
        </div>
        <ResponsiveContainer width="100%" height={200}>
          <AreaChart data={MOCK_EQUITY} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#00d992" stopOpacity={0.2} />
                <stop offset="95%" stopColor="#00d992" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
            <XAxis dataKey="day" tick={{ fontSize: 10, fill: 'rgba(255,255,255,0.3)', fontFamily: 'IBM Plex Mono' }} tickLine={false} axisLine={false} />
            <YAxis tick={{ fontSize: 10, fill: 'rgba(255,255,255,0.3)', fontFamily: 'IBM Plex Mono' }} tickLine={false} axisLine={false} tickFormatter={v => `$${(v/1000).toFixed(1)}k`} />
            <Tooltip content={<CustomTooltip />} />
            <Area type="monotone" dataKey="equity" stroke="#00d992" strokeWidth={1.5} fill="url(#eqGrad)" dot={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 280px', gap: 16 }}>

        {/* Open positions table */}
        <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)', borderRadius: 'var(--radius-lg)', overflow: 'hidden' }}>
          <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-dim)' }}>
            <span style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 500 }}>Open positions</span>
          </div>
          {positions.length === 0 ? (
            <div style={{ padding: '40px 16px', textAlign: 'center', color: 'var(--text-tertiary)', fontSize: 13 }}>
              No open positions
            </div>
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ background: 'var(--bg-base)' }}>
                  {['Symbol', 'Dir', 'Entry', 'Current', 'Size', 'P&L', 'SL / TP', 'Actions'].map(h => (
                    <th key={h} style={{ padding: '8px 12px', textAlign: 'left', fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text-tertiary)', fontWeight: 500, letterSpacing: '0.06em', textTransform: 'uppercase', borderBottom: '1px solid var(--border-dim)' }}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {positions.map(pos => (
                  <tr key={pos.id} style={{ borderBottom: '1px solid var(--border-dim)' }}>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontWeight: 500 }}>
                      {pos.symbol.replace('USDT', '/USDT')}
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <span className={`badge ${pos.direction === 'long' ? 'badge-long' : 'badge-short'}`}>
                        {pos.direction === 'long' ? '▲' : '▼'} {pos.direction.toUpperCase()}
                      </span>
                    </td>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontSize: 12 }}>
                      {pos.entryPrice.toLocaleString('en-US', { minimumFractionDigits: 2 })}
                    </td>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontSize: 12, color: pos.currentPrice > pos.entryPrice ? 'var(--green)' : 'var(--red)' }}>
                      {pos.currentPrice.toLocaleString('en-US', { minimumFractionDigits: 2 })}
                    </td>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontSize: 12 }}>
                      {pos.size} <span style={{ color: 'var(--text-tertiary)' }}>(${pos.sizeUsd.toFixed(0)})</span>
                    </td>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontSize: 12, fontWeight: 500, color: pos.unrealisedPnl >= 0 ? 'var(--green)' : 'var(--red)' }}>
                      {pos.unrealisedPnl >= 0 ? '+' : ''}${pos.unrealisedPnl.toFixed(2)}
                      <span style={{ fontSize: 10, marginLeft: 4 }}>({pos.unrealisedPnlPct >= 0 ? '+' : ''}{pos.unrealisedPnlPct.toFixed(2)}%)</span>
                    </td>
                    <td style={{ padding: '10px 12px', fontFamily: 'var(--font-mono)', fontSize: 11 }}>
                      <span style={{ color: 'var(--red)' }}>{pos.stopLoss.toFixed(2)}</span>
                      <span style={{ color: 'var(--text-tertiary)' }}> / </span>
                      <span style={{ color: 'var(--green)' }}>{pos.takeProfit.toFixed(2)}</span>
                    </td>
                    <td style={{ padding: '10px 12px' }}>
                      <button className="btn btn-danger btn-sm">Close</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Monthly P&L bars */}
        <div style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)', borderRadius: 'var(--radius-lg)', padding: '16px', overflow: 'hidden' }}>
          <div style={{ fontFamily: 'var(--font-display)', fontSize: 13, fontWeight: 500, marginBottom: 16 }}>Monthly P&L</div>
          <ResponsiveContainer width="100%" height={160}>
            <BarChart data={MOCK_MONTHLY} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
              <XAxis dataKey="month" tick={{ fontSize: 10, fill: 'rgba(255,255,255,0.3)', fontFamily: 'IBM Plex Mono' }} tickLine={false} axisLine={false} />
              <YAxis tick={{ fontSize: 10, fill: 'rgba(255,255,255,0.3)', fontFamily: 'IBM Plex Mono' }} tickLine={false} axisLine={false} tickFormatter={v => `${v}%`} />
              <Tooltip
                contentStyle={{ background: 'var(--bg-overlay)', border: '1px solid var(--border-soft)', borderRadius: 6, fontSize: 12 }}
                formatter={(v: any) => [`${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%`, 'Return']}
              />
              <Bar dataKey="pct" radius={[3, 3, 0, 0]}>
                {MOCK_MONTHLY.map((entry, index) => (
                  <Cell key={index} fill={entry.pct >= 0 ? 'rgba(0,217,146,0.7)' : 'rgba(255,77,106,0.7)'} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 4 }}>
            {MOCK_MONTHLY.map(m => (
              <div key={m.month} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                <span style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>{m.month}</span>
                <span style={{ fontFamily: 'var(--font-mono)', color: m.pnl >= 0 ? 'var(--green)' : 'var(--red)', fontWeight: 500 }}>
                  {m.pnl >= 0 ? '+' : ''}${m.pnl}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
