import { useState, useEffect, useRef } from "react";
import { LineChart, Line, AreaChart, Area, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine } from "recharts";

// ── Mock data generators ──────────────────────────────────────────────────────

function generateCandles(n = 80) {
  const candles = [];
  let price = 44800;
  for (let i = 0; i < n; i++) {
    const vol = (Math.random() - 0.48) * 600;
    const open = price;
    const close = price + vol;
    const high = Math.max(open, close) + Math.random() * 200;
    const low = Math.min(open, close) - Math.random() * 200;
    candles.push({
      t: i,
      open: +open.toFixed(2),
      high: +high.toFixed(2),
      low: +low.toFixed(2),
      close: +close.toFixed(2),
      volume: Math.floor(Math.random() * 8000 + 2000),
    });
    price = close;
  }
  return candles;
}

function generateEquityCurve(n = 60) {
  const data = [];
  let equity = 10000;
  for (let i = 0; i < n; i++) {
    equity += (Math.random() - 0.43) * 280;
    data.push({ day: i + 1, equity: +equity.toFixed(2) });
  }
  return data;
}

const SIGNALS = [
  {
    symbol: "BTC/USDT", direction: "LONG", confidence: 0.81, entry: 44820,
    sl: 43900, tp: 46900, rr: 2.31, strength: "Very Strong",
    reasons: ["Bullish OB @ 44500", "FVG fill zone", "BOS confirmed", "RSI 56 — bullish zone", "Volume +34% above avg"],
    timeframe: "4H",
  },
  {
    symbol: "ETH/USDT", direction: "SHORT", confidence: 0.67, entry: 2388,
    sl: 2430, tp: 2220, rr: 2.14, strength: "Strong",
    reasons: ["Bearish OB rejection", "MACD bearish cross", "Below VWAP", "EMA death cross"],
    timeframe: "1H",
  },
  {
    symbol: "SOL/USDT", direction: "LONG", confidence: 0.54, entry: 142.4,
    sl: 137.2, tp: 155.8, rr: 2.58, strength: "Moderate",
    reasons: ["Demand zone test", "RSI oversold (28)", "Equal lows liquidity grab"],
    timeframe: "1H",
  },
];

const OPEN_TRADES = [
  { symbol: "BTC/USDT", dir: "LONG", entry: 43200, current: 44820, size: 0.12, pnl: +194.4, pnlPct: +3.75, sl: 42500, tp: 46000 },
  { symbol: "AVAX/USDT", dir: "SHORT", entry: 36.8, current: 35.2, size: 14, pnl: +22.4, pnlPct: +4.35, sl: 38.5, tp: 32.0 },
];

// ── Sub-components ────────────────────────────────────────────────────────────

function Pill({ value, green, red }) {
  const isGreen = green || (value > 0 && !red);
  const isRed = red || value < 0;
  return (
    <span style={{
      display: "inline-block", fontSize: 11, fontWeight: 500, padding: "2px 7px",
      borderRadius: 99, background: isGreen ? "var(--color-background-success)" : isRed ? "var(--color-background-danger)" : "var(--color-background-secondary)",
      color: isGreen ? "var(--color-text-success)" : isRed ? "var(--color-text-danger)" : "var(--color-text-secondary)",
    }}>{value}</span>
  );
}

function StatCard({ label, value, sub, color }) {
  return (
    <div style={{ background: "var(--color-background-secondary)", borderRadius: "var(--border-radius-md)", padding: "0.75rem 1rem" }}>
      <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 500, color: color || "var(--color-text-primary)" }}>{value}</div>
      {sub && <div style={{ fontSize: 11, color: "var(--color-text-tertiary)", marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

function SignalCard({ sig, onSelect, selected }) {
  const isLong = sig.direction === "LONG";
  const confPct = Math.round(sig.confidence * 100);
  return (
    <div
      onClick={() => onSelect(sig)}
      style={{
        border: selected ? "1.5px solid var(--color-border-info)" : "0.5px solid var(--color-border-tertiary)",
        borderRadius: "var(--border-radius-lg)", padding: "0.85rem 1rem", cursor: "pointer",
        background: "var(--color-background-primary)",
        transition: "border-color 0.15s",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontWeight: 500, fontSize: 14 }}>{sig.symbol}</span>
          <Pill value={sig.direction} green={isLong} red={!isLong} />
          <span style={{ fontSize: 11, color: "var(--color-text-tertiary)" }}>{sig.timeframe}</span>
        </div>
        <div style={{ textAlign: "right" }}>
          <div style={{ fontSize: 11, color: "var(--color-text-secondary)" }}>Confidence</div>
          <div style={{ fontWeight: 500, color: confPct >= 75 ? "var(--color-text-success)" : confPct >= 55 ? "var(--color-text-warning)" : "var(--color-text-danger)" }}>
            {confPct}%
          </div>
        </div>
      </div>
      <div style={{ height: 4, borderRadius: 2, background: "var(--color-background-tertiary)", marginBottom: 8 }}>
        <div style={{ height: 4, borderRadius: 2, width: `${confPct}%`, background: confPct >= 75 ? "var(--color-text-success)" : confPct >= 55 ? "var(--color-text-warning)" : "var(--color-text-danger)" }} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 4, fontSize: 11 }}>
        <div><span style={{ color: "var(--color-text-secondary)" }}>Entry</span><br /><strong>{sig.entry.toLocaleString()}</strong></div>
        <div><span style={{ color: "var(--color-text-secondary)" }}>SL</span><br /><span style={{ color: "var(--color-text-danger)" }}>{sig.sl.toLocaleString()}</span></div>
        <div><span style={{ color: "var(--color-text-secondary)" }}>TP</span><br /><span style={{ color: "var(--color-text-success)" }}>{sig.tp.toLocaleString()}</span></div>
        <div><span style={{ color: "var(--color-text-secondary)" }}>R:R</span><br /><strong>1:{sig.rr}</strong></div>
      </div>
      <div style={{ marginTop: 8, fontSize: 11, color: "var(--color-text-tertiary)" }}>
        {sig.strength} · {sig.reasons.length} confirmations
      </div>
    </div>
  );
}

function MiniChart({ data }) {
  const isUp = data[data.length - 1]?.close > data[0]?.close;
  return (
    <ResponsiveContainer width="100%" height={120}>
      <AreaChart data={data.slice(-40)} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="gUp" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#1D9E75" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#1D9E75" stopOpacity={0} />
          </linearGradient>
          <linearGradient id="gDown" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#E24B4A" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#E24B4A" stopOpacity={0} />
          </linearGradient>
        </defs>
        <Area type="monotone" dataKey="close" stroke={isUp ? "#1D9E75" : "#E24B4A"} strokeWidth={1.5}
          fill={`url(#${isUp ? "gUp" : "gDown"})`} dot={false} />
        <Tooltip
          contentStyle={{ background: "var(--color-background-primary)", border: "0.5px solid var(--color-border-tertiary)", borderRadius: 6, fontSize: 11 }}
          formatter={(v) => ["$" + v.toLocaleString(), "Price"]}
          labelFormatter={() => ""}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

function VolumeChart({ data }) {
  return (
    <ResponsiveContainer width="100%" height={60}>
      <BarChart data={data.slice(-40)} margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
        <Bar dataKey="volume" fill="var(--color-background-info)" opacity={0.6} />
      </BarChart>
    </ResponsiveContainer>
  );
}

function EquityChart({ data }) {
  const start = data[0]?.equity || 10000;
  const end = data[data.length - 1]?.equity || 10000;
  const isUp = end >= start;
  return (
    <ResponsiveContainer width="100%" height={140}>
      <AreaChart data={data} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="gEq" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor={isUp ? "#1D9E75" : "#E24B4A"} stopOpacity={0.25} />
            <stop offset="95%" stopColor={isUp ? "#1D9E75" : "#E24B4A"} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border-tertiary)" />
        <XAxis dataKey="day" tick={{ fontSize: 10, fill: "var(--color-text-tertiary)" }} tickLine={false} />
        <YAxis tick={{ fontSize: 10, fill: "var(--color-text-tertiary)" }} tickLine={false} axisLine={false} tickFormatter={v => "$" + (v / 1000).toFixed(1) + "k"} />
        <ReferenceLine y={10000} stroke="var(--color-border-secondary)" strokeDasharray="4 4" />
        <Tooltip
          contentStyle={{ background: "var(--color-background-primary)", border: "0.5px solid var(--color-border-tertiary)", borderRadius: 6, fontSize: 11 }}
          formatter={(v) => ["$" + v.toFixed(2), "Equity"]}
        />
        <Area type="monotone" dataKey="equity" stroke={isUp ? "#1D9E75" : "#E24B4A"} strokeWidth={1.5} fill="url(#gEq)" dot={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

// ── Main Dashboard ────────────────────────────────────────────────────────────

export default function TradingDashboard() {
  const [candles] = useState(() => generateCandles(80));
  const [equityCurve] = useState(() => generateEquityCurve(60));
  const [selectedSignal, setSelectedSignal] = useState(SIGNALS[0]);
  const [activeTab, setActiveTab] = useState("signals");
  const [paperMode] = useState(true);
  const [livePrice, setLivePrice] = useState(44820);
  const [pnl] = useState({ day: +312.4, dayPct: +3.12, total: +1840.6, totalPct: +18.4 });

  // Simulate live price ticks
  useEffect(() => {
    const iv = setInterval(() => {
      setLivePrice(p => +(p + (Math.random() - 0.49) * 40).toFixed(2));
    }, 1800);
    return () => clearInterval(iv);
  }, []);

  const tabs = ["signals", "portfolio", "analysis", "journal"];

  return (
    <div style={{ fontFamily: "var(--font-sans)", color: "var(--color-text-primary)", padding: "0 0 1.5rem" }}>
      <h2 className="sr-only">AI Trading Bot Dashboard</h2>

      {/* Header */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "0.75rem 1rem", borderBottom: "0.5px solid var(--color-border-tertiary)", marginBottom: "1rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{ width: 8, height: 8, borderRadius: "50%", background: paperMode ? "#EF9F27" : "#1D9E75" }} />
          <span style={{ fontWeight: 500, fontSize: 15 }}>AI Trading Bot</span>
          <Pill value={paperMode ? "PAPER" : "LIVE"} green={!paperMode} />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span style={{ fontSize: 13, color: "var(--color-text-secondary)" }}>BTC/USDT</span>
          <span style={{ fontSize: 16, fontWeight: 500 }}>${livePrice.toLocaleString()}</span>
          <span style={{ fontSize: 12, padding: "3px 8px", borderRadius: 99, background: "var(--color-background-danger)", color: "var(--color-text-danger)" }}>
            🛑 Emergency Stop
          </span>
        </div>
      </div>

      {/* Stats row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, padding: "0 1rem", marginBottom: "1rem" }}>
        <StatCard label="Account balance" value="$11,840" sub="Paper trading" />
        <StatCard label="Today's P&L" value={`${pnl.day > 0 ? "+" : ""}$${pnl.day.toFixed(2)}`} sub={`${pnl.dayPct > 0 ? "+" : ""}${pnl.dayPct.toFixed(2)}%`} color={pnl.day > 0 ? "var(--color-text-success)" : "var(--color-text-danger)"} />
        <StatCard label="Open trades" value={OPEN_TRADES.length} sub="2 positions active" />
        <StatCard label="Win rate (30d)" value="64%" sub="38 trades · 1.2 PF" />
      </div>

      {/* Mini chart */}
      <div style={{ padding: "0 1rem", marginBottom: "0.75rem" }}>
        <div style={{ border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)", padding: "0.75rem 1rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
            <span style={{ fontSize: 13, fontWeight: 500 }}>BTC/USDT · 4H chart</span>
            <div style={{ display: "flex", gap: 6 }}>
              {["1H", "4H", "1D", "1W"].map(tf => (
                <button key={tf} style={{ fontSize: 11, padding: "2px 7px", borderRadius: 4, border: "0.5px solid var(--color-border-tertiary)", background: tf === "4H" ? "var(--color-background-secondary)" : "transparent", cursor: "pointer" }}>{tf}</button>
              ))}
            </div>
          </div>
          <MiniChart data={candles} />
          <VolumeChart data={candles} />
        </div>
      </div>

      {/* Tabs */}
      <div style={{ padding: "0 1rem" }}>
        <div style={{ display: "flex", gap: 0, borderBottom: "0.5px solid var(--color-border-tertiary)", marginBottom: "1rem" }}>
          {tabs.map(tab => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              style={{
                padding: "7px 14px", fontSize: 13, border: "none", background: "transparent", cursor: "pointer",
                borderBottom: activeTab === tab ? "2px solid var(--color-text-primary)" : "2px solid transparent",
                color: activeTab === tab ? "var(--color-text-primary)" : "var(--color-text-secondary)",
                fontWeight: activeTab === tab ? 500 : 400,
                transition: "color 0.12s",
                textTransform: "capitalize",
              }}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Signals tab */}
        {activeTab === "signals" && (
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem" }}>
            <div>
              <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 8 }}>Active signals ({SIGNALS.length})</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {SIGNALS.map((s, i) => (
                  <SignalCard key={i} sig={s} onSelect={setSelectedSignal} selected={selectedSignal?.symbol === s.symbol} />
                ))}
              </div>
            </div>
            <div>
              {selectedSignal && (
                <div style={{ border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)", padding: "1rem" }}>
                  <div style={{ fontWeight: 500, fontSize: 14, marginBottom: 12 }}>
                    {selectedSignal.symbol} · {selectedSignal.direction} · {selectedSignal.timeframe}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 6 }}>AI reasoning</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 5, marginBottom: 14 }}>
                    {selectedSignal.reasons.map((r, i) => (
                      <div key={i} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                        <div style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--color-text-success)", flexShrink: 0 }} />
                        {r}
                      </div>
                    ))}
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginBottom: 14 }}>
                    <div style={{ background: "var(--color-background-success)", borderRadius: "var(--border-radius-md)", padding: "0.5rem 0.75rem" }}>
                      <div style={{ fontSize: 10, color: "var(--color-text-success)" }}>Take profit</div>
                      <div style={{ fontWeight: 500, color: "var(--color-text-success)" }}>{selectedSignal.tp.toLocaleString()}</div>
                    </div>
                    <div style={{ background: "var(--color-background-danger)", borderRadius: "var(--border-radius-md)", padding: "0.5rem 0.75rem" }}>
                      <div style={{ fontSize: 10, color: "var(--color-text-danger)" }}>Stop loss</div>
                      <div style={{ fontWeight: 500, color: "var(--color-text-danger)" }}>{selectedSignal.sl.toLocaleString()}</div>
                    </div>
                  </div>
                  <div style={{ fontSize: 11, color: "var(--color-text-tertiary)", marginBottom: 10, padding: "8px", background: "var(--color-background-warning)", borderRadius: "var(--border-radius-md)" }}>
                    ⚠️ Paper trading — no real funds at risk. Enable live trading only after 30+ days paper trading with consistent results.
                  </div>
                  <button style={{ width: "100%", padding: "8px", borderRadius: "var(--border-radius-md)", border: "0.5px solid var(--color-border-secondary)", background: "var(--color-background-secondary)", cursor: "pointer", fontSize: 13, fontWeight: 500 }}>
                    Execute paper trade ↗
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Portfolio tab */}
        {activeTab === "portfolio" && (
          <div>
            <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 8 }}>Equity curve (60 days)</div>
            <div style={{ border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)", padding: "0.75rem 1rem", marginBottom: "1rem" }}>
              <EquityChart data={equityCurve} />
            </div>
            <div style={{ fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 8 }}>Open positions</div>
            <div style={{ border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)", overflow: "hidden" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ background: "var(--color-background-secondary)" }}>
                    {["Symbol", "Dir", "Entry", "Current", "Size", "P&L", "SL / TP"].map(h => (
                      <th key={h} style={{ padding: "8px 10px", textAlign: "left", fontWeight: 500, color: "var(--color-text-secondary)", borderBottom: "0.5px solid var(--color-border-tertiary)" }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {OPEN_TRADES.map((t, i) => (
                    <tr key={i} style={{ borderBottom: "0.5px solid var(--color-border-tertiary)" }}>
                      <td style={{ padding: "8px 10px", fontWeight: 500 }}>{t.symbol}</td>
                      <td style={{ padding: "8px 10px" }}><Pill value={t.dir} green={t.dir === "LONG"} red={t.dir === "SHORT"} /></td>
                      <td style={{ padding: "8px 10px" }}>{t.entry.toLocaleString()}</td>
                      <td style={{ padding: "8px 10px" }}>{t.current.toLocaleString()}</td>
                      <td style={{ padding: "8px 10px" }}>{t.size}</td>
                      <td style={{ padding: "8px 10px", color: t.pnl > 0 ? "var(--color-text-success)" : "var(--color-text-danger)", fontWeight: 500 }}>
                        {t.pnl > 0 ? "+" : ""}${t.pnl.toFixed(2)} ({t.pnlPct > 0 ? "+" : ""}{t.pnlPct.toFixed(2)}%)
                      </td>
                      <td style={{ padding: "8px 10px", fontSize: 11 }}>
                        <span style={{ color: "var(--color-text-danger)" }}>{t.sl.toLocaleString()}</span>
                        <span style={{ color: "var(--color-text-tertiary)" }}> / </span>
                        <span style={{ color: "var(--color-text-success)" }}>{t.tp.toLocaleString()}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Analysis tab */}
        {activeTab === "analysis" && (
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem" }}>
            {[
              { label: "Market structure", value: "Bullish", sub: "Higher highs · higher lows", color: "var(--color-text-success)" },
              { label: "HTF bias (1D)", value: "Bullish", sub: "EMA stack aligned", color: "var(--color-text-success)" },
              { label: "RSI (1H)", value: "56.4", sub: "Bullish zone", color: "var(--color-text-primary)" },
              { label: "MACD (4H)", value: "Bullish cross", sub: "Histogram expanding", color: "var(--color-text-success)" },
              { label: "Key S/R level", value: "$44,500", sub: "Order block zone", color: "var(--color-text-primary)" },
              { label: "Active FVGs", value: "3 bullish · 1 bearish", sub: "Nearest @ $44,650", color: "var(--color-text-primary)" },
            ].map((item, i) => (
              <div key={i} style={{ border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)", padding: "0.75rem 1rem" }}>
                <div style={{ fontSize: 11, color: "var(--color-text-secondary)", marginBottom: 4 }}>{item.label}</div>
                <div style={{ fontSize: 16, fontWeight: 500, color: item.color }}>{item.value}</div>
                <div style={{ fontSize: 11, color: "var(--color-text-tertiary)", marginTop: 2 }}>{item.sub}</div>
              </div>
            ))}
          </div>
        )}

        {/* Journal tab */}
        {activeTab === "journal" && (
          <div style={{ fontSize: 13, color: "var(--color-text-secondary)", textAlign: "center", padding: "2rem", border: "0.5px solid var(--color-border-tertiary)", borderRadius: "var(--border-radius-lg)" }}>
            Trade journal — full history, P&L breakdown, and ML feedback loop will appear here once connected to the backend.
          </div>
        )}
      </div>
    </div>
  );
}
