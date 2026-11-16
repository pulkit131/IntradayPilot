import type { Opportunity, Overview, PaperEvaluation, PaperTrade, Performance, RiskSettings, StrategyReview } from './types'
import { supabase } from './auth'

// Relative requests use the Vercel same-domain /api rewrite in production.
const base = import.meta.env.VITE_API_BASE_URL ?? ''

async function authHeaders(json = false): Promise<HeadersInit> {
  const headers: Record<string, string> = json ? { 'Content-Type': 'application/json' } : {}
  if (supabase) {
    const { data, error } = await supabase.auth.getSession()
    if (error) throw new Error('Could not read your sign-in session.')
    if (data.session?.access_token) headers.Authorization = `Bearer ${data.session.access_token}`
  }
  return headers
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(`${base}${path}`, { ...init, headers: { ...await authHeaders(Boolean(init.body)), ...init.headers } })
}

async function requestError(response: Response, fallback: string): Promise<Error> {
  if (response.status === 401) return new Error('Your session expired. Please sign in again.')
  try {
    const body = await response.json() as { detail?: unknown; message?: unknown }
    const detail = formatErrorDetail(body.detail) ?? formatErrorDetail(body.message)
    return new Error(detail ?? `${fallback} (HTTP ${response.status})`)
  } catch {
    return new Error(`${fallback} (HTTP ${response.status})`)
  }
}

function formatErrorDetail(value: unknown): string | null {
  if (typeof value === 'string' && value.trim()) return value
  if (Array.isArray(value)) {
    const messages = value.map(item => {
      if (!item || typeof item !== 'object') return null
      const error = item as { msg?: unknown; loc?: unknown }
      if (typeof error.msg !== 'string') return null
      const location = Array.isArray(error.loc)
        ? error.loc.filter(part => typeof part === 'string' || typeof part === 'number').join('.')
        : ''
      return location ? `${location}: ${error.msg}` : error.msg
    }).filter((message): message is string => Boolean(message))
    return messages.length ? messages.join('; ') : null
  }
  if (value && typeof value === 'object') {
    const error = value as { message?: unknown; hint?: unknown; code?: unknown }
    const parts = [error.message, error.hint]
      .filter((part): part is string => typeof part === 'string' && Boolean(part.trim()))
    if (typeof error.code === 'string' && error.code) parts.unshift(`Error ${error.code}`)
    return parts.length ? parts.join('. ') : null
  }
  return null
}

async function get<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw await requestError(response, `${path} failed (HTTP ${response.status})`)
  return response.json() as Promise<T>
}

export const api = {
  health: () => get<{
    status: 'ok' | 'degraded'
    mode: string
    supabase_auth_configured: boolean
    supabase_database_configured: boolean
  }>('/api/health'),
  settings: () => get<RiskSettings>('/api/settings'),
  saveSettings: async (payload: Pick<RiskSettings, 'paper_capital_inr' | 'paper_risk_percent' | 'daily_allocation_inr' | 'auto_paper_enabled'>) => {
    const response = await request('/api/settings', { method: 'PUT', body: JSON.stringify(payload) })
    if (!response.ok) throw await requestError(response, 'Could not save your risk settings.')
    return response.json() as Promise<RiskSettings>
  },
  overview: () => get<Overview>('/api/overview'),
  opportunities: () => get<{
    opportunities: Opportunity[]
    auto_paper_pause_reason: string | null
    auto_paper_status: string | null
  }>('/api/opportunities'),
  universe: () => get<{ symbol: string; company: string }[]>('/api/universe'),
  trades: () => get<PaperTrade[]>('/api/trades'),
  performance: () => get<Performance>('/api/performance'),
  evaluation: () => get<PaperEvaluation>('/api/evaluation'),
  strategyReview: () => get<StrategyReview>('/api/strategy-review'),
  openTrade: async (trade: Pick<PaperTrade, 'symbol' | 'direction' | 'entry' | 'stop_loss' | 'target' | 'target_one' | 'quantity' | 'signal_reason'>) => {
    const response = await request('/api/trades', {
      method: 'POST',
      body: JSON.stringify(trade),
    })
    if (!response.ok) throw await requestError(response, 'Could not save paper trade.')
    return response.json() as Promise<PaperTrade>
  },
  closeTrade: async (id: number, exitPrice: number, status: 'manual' | 'target' | 'stop' = 'manual') => {
    const response = await request(`/api/trades/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ exit_price: exitPrice, status }),
    })
    if (!response.ok) throw await requestError(response, 'Could not close paper trade.')
    return response.json() as Promise<PaperTrade>
  },
  backtest: async (payload: { symbol: string; start: string; end: string; initial_capital: number; risk_percent: number; brokerage_percent: number; slippage_percent: number }) => {
    const response = await request('/api/backtest', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    if (!response.ok) {
      throw await requestError(response, 'Backtest could not be completed.')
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
