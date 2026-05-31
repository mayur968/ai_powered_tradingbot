// src/components/charts/TradingChart.tsx
'use client';

import { useEffect, useRef, useCallback } from 'react';
import { useTradingStore } from '@/store';

// Lightweight Charts types (v4)
type IChartApi = any;
type ISeriesApi = any;

const ZONE_COLORS: Record<string, { bg: string; border: string }> = {
  fvg_bullish:          { bg: 'rgba(0,217,146,0.08)',  border: 'rgba(0,217,146,0.4)' },
  fvg_bearish:          { bg: 'rgba(255,77,106,0.08)', border: 'rgba(255,77,106,0.4)' },
  ob_bullish:           { bg: 'rgba(0,217,146,0.12)',  border: 'rgba(0,217,146,0.6)' },
  ob_bearish:           { bg: 'rgba(255,77,106,0.12)', border: 'rgba(255,77,106,0.6)' },
  bos_bullish:          { bg: 'rgba(77,158,255,0.06)', border: 'rgba(77,158,255,0.5)' },
  bos_bearish:          { bg: 'rgba(255,77,106,0.06)', border: 'rgba(255,77,106,0.5)' },
  choch_bullish:        { bg: 'rgba(167,139,250,0.1)', border: 'rgba(167,139,250,0.6)' },
  choch_bearish:        { bg: 'rgba(167,139,250,0.1)', border: 'rgba(167,139,250,0.6)' },
  liquidity_high:       { bg: 'rgba(245,166,35,0.06)', border: 'rgba(245,166,35,0.5)' },
  liquidity_low:        { bg: 'rgba(245,166,35,0.06)', border: 'rgba(245,166,35,0.5)' },
  supply:               { bg: 'rgba(255,77,106,0.07)', border: 'rgba(255,77,106,0.35)' },
  demand:               { bg: 'rgba(0,217,146,0.07)',  border: 'rgba(0,217,146,0.35)' },
};

export default function TradingChart() {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi | null>(null);
  const ema20Ref = useRef<ISeriesApi | null>(null);
  const ema50Ref = useRef<ISeriesApi | null>(null);
  const ema200Ref = useRef<ISeriesApi | null>(null);
  const vwapRef = useRef<ISeriesApi | null>(null);
  const zoneSeriesRefs = useRef<any[]>([]);

  const {
    activeSymbol, activeTimeframe, candles, zones,
    showFVG, showOrderBlocks, showLiquidity,
    showBOSCHOCH, showSupplyDemand, showEMA, showVWAP,
    signals, selectedSignal,
  } = useTradingStore();

  const candleKey = `${activeSymbol}:${activeTimeframe}`;
  const currentCandles = candles[candleKey] || [];

  // ── Init chart ─────────────────────────────────────────────────────────

  useEffect(() => {
    if (!containerRef.current) return;
    if (typeof window === 'undefined') return;

    let chart: IChartApi;

    const init = async () => {
      const { createChart, CrosshairMode, LineStyle } = await import('lightweight-charts');
      if (!containerRef.current) return;

      chart = createChart(containerRef.current, {
        width: containerRef.current.clientWidth,
        height: containerRef.current.clientHeight,
        layout: {
          background: { color: 'transparent' },
          textColor: 'rgba(255,255,255,0.45)',
          fontFamily: "'IBM Plex Mono', monospace",
          fontSize: 11,
        },
        grid: {
          vertLines: { color: 'rgba(255,255,255,0.04)' },
          horzLines: { color: 'rgba(255,255,255,0.04)' },
        },
        crosshair: {
          mode: CrosshairMode.Normal,
          vertLine: { color: 'rgba(245,166,35,0.4)', style: LineStyle.Dashed, labelBackgroundColor: '#1c2535' },
          horzLine: { color: 'rgba(245,166,35,0.4)', style: LineStyle.Dashed, labelBackgroundColor: '#1c2535' },
        },
        rightPriceScale: {
          borderColor: 'rgba(255,255,255,0.06)',
          textColor: 'rgba(255,255,255,0.4)',
        },
        timeScale: {
          borderColor: 'rgba(255,255,255,0.06)',
          timeVisible: true,
          secondsVisible: false,
          fixLeftEdge: false,
          fixRightEdge: false,
        },
        handleScroll: true,
        handleScale: true,
      });

      chartRef.current = chart;

      // Candlestick series
      candleSeriesRef.current = chart.addCandlestickSeries({
        upColor: '#00d992',
        downColor: '#ff4d6a',
        borderUpColor: '#00d992',
        borderDownColor: '#ff4d6a',
        wickUpColor: 'rgba(0,217,146,0.7)',
        wickDownColor: 'rgba(255,77,106,0.7)',
        priceLineVisible: true,
        priceLineColor: 'rgba(245,166,35,0.6)',
        priceLineStyle: LineStyle.Dashed,
      });

      // Volume series (histogram, below candles)
      volumeSeriesRef.current = chart.addHistogramSeries({
        color: 'rgba(77,158,255,0.3)',
        priceFormat: { type: 'volume' },
        priceScaleId: 'volume',
        scaleMargins: { top: 0.85, bottom: 0 },
      });

      // EMA lines
      ema20Ref.current = chart.addLineSeries({
        color: 'rgba(0,217,146,0.7)',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      ema50Ref.current = chart.addLineSeries({
        color: 'rgba(77,158,255,0.7)',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      ema200Ref.current = chart.addLineSeries({
        color: 'rgba(245,166,35,0.5)',
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      // VWAP
      vwapRef.current = chart.addLineSeries({
        color: 'rgba(167,139,250,0.8)',
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });

      // Resize observer
      const resizeObserver = new ResizeObserver(() => {
        if (containerRef.current && chartRef.current) {
          chartRef.current.applyOptions({
            width: containerRef.current.clientWidth,
            height: containerRef.current.clientHeight,
          });
        }
      });
      if (containerRef.current) resizeObserver.observe(containerRef.current);

      return () => resizeObserver.disconnect();
    };

    init();

    return () => {
      if (chart) chart.remove();
      chartRef.current = null;
    };
  }, []);

  // ── Feed candle data ────────────────────────────────────────────────────

  useEffect(() => {
    if (!candleSeriesRef.current || currentCandles.length === 0) return;

    const candleData = currentCandles.map(c => ({
      time: c.time as any,
      open: c.open, high: c.high, low: c.low, close: c.close,
    }));

    const volumeData = currentCandles.map(c => ({
      time: c.time as any,
      value: c.volume,
      color: c.close >= c.open ? 'rgba(0,217,146,0.3)' : 'rgba(255,77,106,0.3)',
    }));

    candleSeriesRef.current.setData(candleData);
    volumeSeriesRef.current?.setData(volumeData);

    // Compute EMAs
    if (showEMA && currentCandles.length >= 20) {
      const ema20 = computeEMA(currentCandles.map(c => c.close), 20);
      const ema50 = computeEMA(currentCandles.map(c => c.close), 50);
      const ema200 = computeEMA(currentCandles.map(c => c.close), 200);

      ema20Ref.current?.setData(
        ema20.map((v, i) => ({ time: currentCandles[i].time as any, value: v })).filter(d => d.value !== null)
      );
      ema50Ref.current?.setData(
        ema50.map((v, i) => ({ time: currentCandles[i].time as any, value: v })).filter(d => d.value !== null)
      );
      ema200Ref.current?.setData(
        ema200.map((v, i) => ({ time: currentCandles[i].time as any, value: v })).filter(d => d.value !== null)
      );
    } else {
      ema20Ref.current?.setData([]);
      ema50Ref.current?.setData([]);
      ema200Ref.current?.setData([]);
    }

    // VWAP (cumulative since first bar)
    if (showVWAP && currentCandles.length >= 2) {
      const vwapData = computeVWAP(currentCandles);
      vwapRef.current?.setData(vwapData.map((v, i) => ({
        time: currentCandles[i].time as any, value: v
      })));
    }

    chartRef.current?.timeScale().fitContent();
  }, [currentCandles, showEMA, showVWAP]);

  // ── Draw SMC zones as price lines / bands ──────────────────────────────

  useEffect(() => {
    if (!candleSeriesRef.current || !chartRef.current) return;

    // Remove old zone price lines
    zoneSeriesRefs.current.forEach(pl => {
      try { candleSeriesRef.current?.removePriceLine(pl); } catch {}
    });
    zoneSeriesRefs.current = [];

    const filteredZones = zones.filter(z => {
      if (z.mitigated) return false;
      if (z.type.includes('fvg') && !showFVG) return false;
      if (z.type.includes('ob_') && !showOrderBlocks) return false;
      if (z.type.includes('liquidity') && !showLiquidity) return false;
      if ((z.type.includes('bos') || z.type.includes('choch')) && !showBOSCHOCH) return false;
      if ((z.type.includes('supply') || z.type.includes('demand')) && !showSupplyDemand) return false;
      return true;
    });

    filteredZones.forEach(zone => {
      const colors = ZONE_COLORS[zone.type] || ZONE_COLORS.fvg_bullish;
      // Draw top and bottom as price lines
      const topLine = candleSeriesRef.current?.createPriceLine({
        price: zone.top,
        color: colors.border,
        lineWidth: 1,
        lineStyle: 2, // dashed
        axisLabelVisible: false,
        title: zone.type.replace(/_/g, ' ').toUpperCase(),
      });
      const bottomLine = candleSeriesRef.current?.createPriceLine({
        price: zone.bottom,
        color: colors.border,
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: false,
        title: '',
      });
      if (topLine) zoneSeriesRefs.current.push(topLine);
      if (bottomLine) zoneSeriesRefs.current.push(bottomLine);
    });
  }, [zones, showFVG, showOrderBlocks, showLiquidity, showBOSCHOCH, showSupplyDemand]);

  // ── Signal markers ─────────────────────────────────────────────────────

  useEffect(() => {
    if (!candleSeriesRef.current || signals.length === 0) return;

    const markers = signals.slice(0, 20).map(sig => ({
      time: Math.floor(sig.timestamp / 1000) as any,
      position: sig.direction === 'long' ? 'belowBar' : 'aboveBar',
      color: sig.direction === 'long' ? '#00d992' : '#ff4d6a',
      shape: sig.direction === 'long' ? 'arrowUp' : 'arrowDown',
      text: `${sig.direction === 'long' ? '▲' : '▼'} ${Math.round(sig.confidence * 100)}%`,
      size: sig.confidence >= 0.75 ? 2 : 1,
    }));

    candleSeriesRef.current.setMarkers(markers);
  }, [signals]);

  return (
    <div ref={containerRef} style={{ width: '100%', height: '100%', position: 'relative' }} />
  );
}

// ── Helpers ──────────────────────────────────────────────────────────────

function computeEMA(closes: number[], period: number): (number | null)[] {
  const k = 2 / (period + 1);
  const result: (number | null)[] = new Array(closes.length).fill(null);
  let ema = closes.slice(0, period).reduce((a, b) => a + b, 0) / period;
  result[period - 1] = ema;
  for (let i = period; i < closes.length; i++) {
    ema = closes[i] * k + ema * (1 - k);
    result[i] = ema;
  }
  return result;
}

function computeVWAP(candles: { high: number; low: number; close: number; volume: number }[]): number[] {
  let cumTPV = 0;
  let cumVol = 0;
  return candles.map(c => {
    const tp = (c.high + c.low + c.close) / 3;
    cumTPV += tp * c.volume;
    cumVol += c.volume;
    return cumVol > 0 ? cumTPV / cumVol : c.close;
  });
}
