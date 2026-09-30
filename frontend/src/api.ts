import type { Opportunity, Overview, PaperTrade, Performance } from './types'

// Relative requests use the Vercel same-domain /api rewrite in production.
const base = import.meta.env.VITE_API_BASE_URL ?? ''

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${base}${path}`)
  if (!response.ok) throw new Error(`Request failed (${response.status})`)
  return response.json() as Promise<T>
}

export const api = {
  settings: () => get<{ paper_capital_inr: number; paper_risk_percent: number; storage_persistent: boolean }>('/api/settings'),
  overview: () => get<Overview>('/api/overview'),
  opportunities: () => get<{ opportunities: Opportunity[] }>('/api/opportunities'),
  universe: () => get<{ symbol: string; company: string }[]>('/api/universe'),
  trades: () => get<PaperTrade[]>('/api/trades'),
  performance: () => get<Performance>('/api/performance'),
  openTrade: async (trade: Pick<PaperTrade, 'symbol' | 'direction' | 'entry' | 'stop_loss' | 'target' | 'quantity' | 'signal_reason'>) => {
    const response = await fetch(`${base}/api/trades`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(trade),
    })
    if (!response.ok) throw new Error('Could not save paper trade.')
    return response.json() as Promise<PaperTrade>
  },
  closeTrade: async (id: number, exitPrice: number, status: 'manual' | 'target' | 'stop' = 'manual') => {
    const response = await fetch(`${base}/api/trades/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exit_price: exitPrice, status }),
    })
    if (!response.ok) throw new Error('Could not close paper trade.')
    return response.json() as Promise<PaperTrade>
  },
  backtest: async (payload: { symbol: string; start: string; end: string; initial_capital: number; risk_percent: number; brokerage_percent: number; slippage_percent: number }) => {
    const response = await fetch(`${base}/api/backtest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!response.ok) {
      const body = await response.json() as { detail?: string }
      throw new Error(body.detail ?? 'Backtest could not be completed.')
    }
    return response.json() as Promise<BacktestResult>
  },
}

export type BacktestResult = {
  symbol: string
  source: string
  timeframe: string
  date_range: { start: string; end: string }
  trades: number
  wins: number
  losses: number
  win_rate: number | null
  average_profit: number
  average_loss: number
  profit_factor: number | null
  max_drawdown: number
  expectancy: number | null
  sharpe: number | null
  total_return: number
  final_equity: number
  equity_curve: { time: number; equity: number }[]
  validation_note: string
}
