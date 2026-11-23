export type DataStatus = {
  source: string
  observed_at: string | null
  freshness_minutes: number | null
  quality: 'good' | 'stale' | 'unavailable' | 'insufficient'
  message: string
}

export type IndexRow = {
  name: string
  symbol: string
  price: number | null
  change_percent: number | null
  status: 'good' | 'stale' | 'unavailable' | 'insufficient'
}

export type Signal = {
  direction: 'BUY' | 'SELL' | 'WAIT'
  enabled: boolean
  reason: string
  entry_low: number | null
  entry_high: number | null
  stop_loss: number | null
  targets: number[]
  risk_reward: number | null
  probability: number | null
  sample_size: number
  signal_strength: number | null
  quantity: number | null
  max_risk_inr: number | null
  expected_net_pnl_inr: number | null
}

export type OrderFlowProxy = {
  label: string
  pressure: string
  volume_imbalance: number
  relative_volume: number
  vwap_deviation_pct: number
  close_location: number
  is_proxy: boolean
}

export type Opportunity = {
  symbol: string
  company: string
  price: number | null
  change_percent: number | null
  opportunity_score: number | null
  indicators: Record<string, number | null>
  timeframe_trend: Record<string, string>
  signal: Signal
  data: DataStatus
  historical_samples: { BUY: number; SELL: number }
  order_flow_proxy: OrderFlowProxy | null
}

export type Overview = {
  indices: IndexRow[]
  bias: string
  bias_reason: string
  breadth: string
  data: DataStatus
  updated_at: string
}

export type PaperTrade = {
  id: number
  symbol: string
  direction: 'BUY' | 'SELL'
  entry: number
  stop_loss: number
  target: number
  target_one: number | null
  trailing_active: boolean
  trail_extreme: number | null
  last_exit_bar_at: string | null
  quantity: number
  signal_reason: string
  status: string
  exit_price: number | null
  pnl: number | null
  gross_pnl: number | null
  estimated_charges: number
  is_automatic: boolean
  created_at: string
  closed_at: string | null
}

export type Performance = {
  closed_trades: number
  wins: number
  losses: number
  win_rate: number | null
  net_pnl: number
  profit_factor: number | null
  model_metrics: null
}

export type PaperEvaluationMetric = {
  observations: number
  resolved_samples: number
  wins: number
  losses: number
  timeouts: number
  unknown: number
  win_rate: number | null
  decisive_win_rate: number | null
  expectancy_r: number | null
}

export type PaperEvaluation = {
  strategy_version: string
  date_span: { start: string | null; end: string | null }
  directional: PaperEvaluationMetric
  wait_long: PaperEvaluationMetric
  wait_short: PaperEvaluationMetric
  total_observations: number
  buy_sell_observations: number
  wait_observations: number
  pending_observations: number
  unknown_observations: number
  note: string
}

export type StrategyReview = {
  strategy_version: string
  status: 'insufficient_data' | 'exploratory'
  minimum_directional_samples: number
  signal_observations: {
    resolved_directional: number
    wins: number
    losses: number
    win_rate: number | null
    expectancy_r: number | null
    all_observations: number
    pending: number
    unknown: number
    indicator_patterns: {
      indicator: string
      split_value: number
      lower_samples: number
      lower_win_rate: number
      higher_samples: number
      higher_win_rate: number
      difference_percentage_points: number
      observation: string
      caution: string
    }[]
  }
  paper_journal: {
    total_trades: number
    open_trades: number
    closed_trades: number
    wins: number
    losses: number
    win_rate: number | null
    net_pnl: number
    profit_factor: number | null
    weak_spots: {
      symbol: string
      direction: string
      closed_trades: number
      win_rate: number
      net_pnl: number
    }[]
    note: string
  }
  summary: string
  guardrails: string[]
}

export type RiskSettings = {
  paper_capital_inr: number
  paper_risk_percent: number
  daily_allocation_inr: number
  daily_allocation_used_inr: number
  daily_allocation_remaining_inr: number
  auto_paper_enabled: boolean
  auto_paper_start_date: string | null
  trading_day: string
}
