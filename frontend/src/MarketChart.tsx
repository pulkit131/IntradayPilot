import { useEffect, useRef, useState } from 'react'
import { createChart, ColorType, CandlestickSeries, HistogramSeries, LineSeries, type UTCTimestamp } from 'lightweight-charts'
import type { Opportunity } from './types'

export default function MarketChart({ selected, darkMode = false, expanded = false }: { selected: Opportunity | null; darkMode?: boolean; expanded?: boolean }) {
  const container = useRef<HTMLDivElement>(null)
  const [chartError, setChartError] = useState(false)

  useEffect(() => {
    setChartError(false)
    if (!container.current || !selected) return
    let active = true
    const chartHeight = container.current.clientHeight
    const chart = createChart(container.current, {
      width: container.current.clientWidth,
      height: chartHeight,
      layout: {
        background: { type: ColorType.Solid, color: darkMode ? '#1b202c' : '#ffffff' },
        textColor: darkMode ? '#a4adbd' : '#7c8498',
        fontFamily: 'DM Sans, sans-serif',
      },
      grid: { vertLines: { color: darkMode ? '#2a3040' : '#f2f3f7' }, horzLines: { color: darkMode ? '#2a3040' : '#f2f3f7' } },
      rightPriceScale: { borderColor: darkMode ? '#343c4d' : '#edf0f5' },
      timeScale: { borderColor: darkMode ? '#343c4d' : '#edf0f5', timeVisible: true, secondsVisible: false },
      crosshair: { vertLine: { color: '#a0a9bd', labelBackgroundColor: '#191f31' }, horzLine: { color: '#a0a9bd', labelBackgroundColor: '#191f31' } },
    })
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: '#1eaa78', downColor: '#e26060', borderVisible: false,
      wickUpColor: '#1eaa78', wickDownColor: '#e26060',
    })
    const line = (color: string, title: string) => chart.addSeries(LineSeries, {
      color, lineWidth: 1, title, lastValueVisible: false, priceLineVisible: false,
    })
    const ema20 = line('#d6a64d', 'EMA20')
    const ema50 = line('#7c80d8', 'EMA50')
    const ema100 = line('#73a1d5', 'EMA100')
    const ema200 = line('#b07fc7', 'EMA200')
    const vwap = line('#40a78b', 'VWAP')
    const volumes = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
      lastValueVisible: false,
      priceLineVisible: false,
    })
    volumes.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    const apiBase = import.meta.env.VITE_API_BASE_URL ?? ''
    fetch(`${apiBase}/api/stocks/${encodeURIComponent(selected.symbol)}/bars`)
      .then(async response => {
        if (!response.ok) throw new Error('Chart data unavailable')
        return response.json() as Promise<{ bars: { time: number; open: number; high: number; low: number; close: number; volume: number; ema20: number | null; ema50: number | null; ema100: number | null; ema200: number | null; vwap: number | null }[] }>
      })
      .then(data => {
        if (!active) return
        candles.setData(data.bars.map(bar => ({ ...bar, time: bar.time as UTCTimestamp })))
        ema20.setData(data.bars.filter(bar => bar.ema20 != null).map(bar => ({ time: bar.time as UTCTimestamp, value: bar.ema20! })))
        ema50.setData(data.bars.filter(bar => bar.ema50 != null).map(bar => ({ time: bar.time as UTCTimestamp, value: bar.ema50! })))
        ema100.setData(data.bars.filter(bar => bar.ema100 != null).map(bar => ({ time: bar.time as UTCTimestamp, value: bar.ema100! })))
        ema200.setData(data.bars.filter(bar => bar.ema200 != null).map(bar => ({ time: bar.time as UTCTimestamp, value: bar.ema200! })))
        vwap.setData(data.bars.filter(bar => bar.vwap != null).map(bar => ({ time: bar.time as UTCTimestamp, value: bar.vwap! })))
        if (selected.signal.enabled) {
          if (selected.signal.entry_low != null) candles.createPriceLine({ price: selected.signal.entry_low, color: '#6e78c7', lineWidth: 1, title: 'Entry low' })
          if (selected.signal.entry_high != null) candles.createPriceLine({ price: selected.signal.entry_high, color: '#6e78c7', lineWidth: 1, title: 'Entry high' })
          if (selected.signal.stop_loss != null) candles.createPriceLine({ price: selected.signal.stop_loss, color: '#d45d5d', lineWidth: 1, title: 'Stop' })
          selected.signal.targets.forEach((target, index) => candles.createPriceLine({
            price: target, color: '#178761', lineWidth: 1, title: `Target ${index + 1}`,
          }))
        }
        volumes.setData(data.bars.map(bar => ({
          time: bar.time as UTCTimestamp, value: bar.volume,
          color: bar.close >= bar.open ? 'rgba(30, 170, 120, .18)' : 'rgba(226, 96, 96, .18)',
        })))
        chart.timeScale().fitContent()
      }).catch(() => { if (active) setChartError(true) })
    const observer = new ResizeObserver(entries => {
      if (entries[0] && active) {
        chart.applyOptions({
          width: entries[0].contentRect.width,
          height: entries[0].contentRect.height,
        })
      }
    })
    observer.observe(container.current)
    return () => { active = false; observer.disconnect(); chart.remove() }
  }, [selected, darkMode, expanded])

  if (!selected || selected.data.quality !== 'good' || chartError) {
    return <div className="chart-empty"><div className="chart-empty-icon">⌁</div><strong>Chart data unavailable</strong><span>Fresh intraday bars will appear here when the provider is reachable.</span></div>
  }
  return <div ref={container} className={`chart-canvas ${expanded ? 'chart-canvas-expanded' : ''}`} />
}
