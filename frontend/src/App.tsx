import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, ArrowDownRight, ArrowUpRight, Bell, BookOpen, ChevronDown, CircleHelp,
  Clock3, Command, Compass, ExternalLink, FileChartColumnIncreasing,
  LayoutDashboard, Menu, MoreHorizontal, Plus, RefreshCw, Search, ShieldCheck,
  SlidersHorizontal, Sparkles, TrendingDown, TrendingUp, X,
} from 'lucide-react'
import { api } from './api'
import type { BacktestResult } from './api'
import MarketChart from './MarketChart'
import type { Opportunity, Overview, PaperTrade, Performance } from './types'

type Tab = 'Overview' | 'Watchlist' | 'Paper journal' | 'Backtest' | 'Model health'

const money = (value: number | null | undefined, decimals = 2) =>
  value == null ? '—' : `₹${value.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`
const percent = (value: number | null | undefined) => value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
const time = (value: string | null | undefined) => value ? new Date(value).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }) : '—'
const indiaDate = (date: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(date)

function App() {
  const [tab, setTab] = useState<Tab>('Overview')
  const [overview, setOverview] = useState<Overview | null>(null)
  const [settings, setSettings] = useState<{ paper_capital_inr: number; paper_risk_percent: number; storage_persistent: boolean } | null>(null)
  const [opportunities, setOpportunities] = useState<Opportunity[]>([])
  const [universe, setUniverse] = useState<{ symbol: string; company: string }[]>([])
  const [trades, setTrades] = useState<PaperTrade[]>([])
  const [performance, setPerformance] = useState<Performance | null>(null)
  const [selected, setSelected] = useState<Opportunity | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [mobileNav, setMobileNav] = useState(false)

  const refresh = useCallback(async (manual = false) => {
    if (manual) setRefreshing(true)
    setError('')
    const outcomes = await Promise.allSettled([
      api.overview().then(setOverview),
      api.opportunities().then(scan => {
        setOpportunities(scan.opportunities)
        setSelected(current => scan.opportunities.find(item => item.symbol === current?.symbol) ?? scan.opportunities[0] ?? null)
      }),
      api.trades().then(setTrades),
      api.performance().then(setPerformance),
      api.universe().then(setUniverse),
      api.settings().then(setSettings),
    ])
    const failure = outcomes.find(result => result.status === 'rejected')
    if (failure?.status === 'rejected') {
      setError(failure.reason instanceof Error ? failure.reason.message : 'Could not reach one or more dashboard services.')
    }
    setLoading(false)
    setRefreshing(false)
  }, [])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => { void refresh() }, 60_000)
    return () => window.clearInterval(timer)
  }, [refresh])

  const activeTrades = useMemo(() => trades.filter(trade => trade.status === 'open'), [trades])
  const stockName = (symbol: string) => opportunities.find(item => item.symbol === symbol)?.company ?? symbol.replace('.NS', '')

  async function acceptTrade(item: Opportunity) {
    const signal = item.signal
    if (!signal.enabled || signal.direction === 'WAIT' || !signal.entry_low || !signal.stop_loss || !signal.targets[0] || !signal.quantity) return
    try {
      await api.openTrade({
        symbol: item.symbol, direction: signal.direction, entry: item.price ?? signal.entry_low,
        stop_loss: signal.stop_loss, target: signal.targets[1] ?? signal.targets[0], quantity: signal.quantity,
        signal_reason: signal.reason,
      })
      setNotice(`Paper ${signal.direction.toLowerCase()} added for ${stockName(item.symbol)}.`)
      await refresh()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Paper trade could not be saved.')
    }
    window.setTimeout(() => setNotice(''), 3500)
  }

  async function closeTrade(trade: PaperTrade) {
    const exit = window.prompt(`Enter paper exit price for ${trade.symbol.replace('.NS', '')}`, trade.entry.toFixed(2))
    if (exit === null) return
    const price = Number(exit)
    if (!Number.isFinite(price) || price <= 0) { setNotice('Enter a valid positive exit price.'); return }
    try {
      await api.closeTrade(trade.id, price)
      setNotice('Paper trade closed and journal updated.')
      await refresh()
    } catch (err) {
      setNotice(err instanceof Error ? err.message : 'Paper trade could not be closed.')
    }
    window.setTimeout(() => setNotice(''), 3500)
  }

  const nav: { name: Tab; icon: typeof LayoutDashboard; badge?: string }[] = [
    { name: 'Overview', icon: LayoutDashboard }, { name: 'Watchlist', icon: Compass },
    { name: 'Paper journal', icon: BookOpen, badge: activeTrades.length ? String(activeTrades.length) : undefined },
    { name: 'Backtest', icon: FileChartColumnIncreasing }, { name: 'Model health', icon: Activity },
  ]
  const displayItems = tab === 'Watchlist' ? opportunities : opportunities.slice(0, 5)
  const n = (symbol: string) => overview?.indices.find(index => index.name === symbol)

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
        <div className="brand"><div className="brand-mark"><span /><span /><span /></div><div className="brand-copy"><b>market<span>desk</span></b><small>INTRADAY INTELLIGENCE</small></div><button className="icon-button mobile-close" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={18}/></button></div>
        <div className="workspace-switch"><div className="workspace-avatar">P</div><div><b>Personal workspace</b><small>Paper trading</small></div><ChevronDown size={15}/></div>
        <div className="nav-label">WORKSPACE</div>
        <nav className="main-nav">{nav.map(item => <button className={`nav-item ${tab === item.name ? 'active' : ''}`} key={item.name} onClick={() => { setTab(item.name); setMobileNav(false) }}><item.icon size={17} strokeWidth={1.8}/><span>{item.name}</span>{item.badge && <em>{item.badge}</em>}{tab === item.name && <i/>}</button>)}</nav>
        <div className="nav-label market-label">MARKET</div>
        <button className="nav-item muted-nav"><TrendingUp size={17} strokeWidth={1.8}/><span>NSE equities</span><span className="live-dot"/></button>
        <div className="sidebar-bottom"><div className="risk-card"><div className="risk-card-top"><ShieldCheck size={16}/><span>Risk guardrails</span><span className="guard-live">ON</span></div><p>Paper only · no broker connected</p><div className="risk-divider"/><div className="risk-stat"><span>Risk per trade</span><b>{settings?.paper_risk_percent ?? '—'}% <ChevronDown size={13}/></b></div></div><button className="help-link"><CircleHelp size={16}/> Help & documentation <ExternalLink size={13}/></button><div className="profile-row"><div className="profile-avatar">TR</div><div><b>Personal account</b><small>Local workspace</small></div><MoreHorizontal size={18}/></div></div>
      </aside>
      {mobileNav && <button className="mobile-scrim" onClick={() => setMobileNav(false)} aria-label="Close navigation"/>}
      <main className="main-area">
        <header className="topbar"><div className="crumbs"><button className="icon-button menu-button" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={19}/></button><span>Workspace</span><span className="crumb-slash">/</span><b>{tab}</b></div><div className="top-actions"><div className={`connection ${overview?.data.quality === 'good' ? 'connected' : ''}`}><span className="status-dot"/>{overview?.data.quality === 'good' ? 'Data connected' : 'Data unavailable'}</div><button className="icon-button search-button" aria-label="Search"><Search size={17}/><kbd><Command size={11}/> K</kbd></button><button className="icon-button top-bell" aria-label="Notifications"><Bell size={17}/><span/></button><div className="top-avatar">TD</div></div></header>
        <div className="page-content">
          {settings?.storage_persistent === false && <div className="storage-banner"><ShieldCheck size={16}/><span><b>Temporary paper journal storage.</b> Vercel's local database is ephemeral and may not be shared between requests. Do not rely on it to keep trade records.</span></div>}
          {error && <div className="error-banner"><CircleHelp size={17}/><div><b>One or more dashboard services could not be reached.</b> {error} Verify the API connection; no signals are being fabricated.</div><button onClick={() => void refresh(true)}><RefreshCw size={14}/> Retry</button></div>}
          {notice && <div className="notice-banner">{notice}<button onClick={() => setNotice('')}><X size={14}/></button></div>}
          {tab === 'Overview' || tab === 'Watchlist' ? <>
            <div className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-dot"/> {new Intl.DateTimeFormat('en-IN', { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric', timeZone: 'Asia/Kolkata' }).format(new Date()).toUpperCase()} <span className="market-open">NSE · INDICATIVE DATA</span></div><h1>{tab === 'Watchlist' ? 'Market watchlist' : 'Market desk, at a glance'} <span className="wave">✳</span></h1><p className="welcome-sub">{tab === 'Watchlist' ? 'Track the liquid names in your intraday universe.' : 'Your market, scanned and in focus.'} <span className="paper-pill"><ShieldCheck size={12}/> PAPER MODE</span></p></div><button className="refresh-button" onClick={() => void refresh(true)} disabled={refreshing}><RefreshCw size={14} className={refreshing ? 'spin' : ''}/>{refreshing ? 'Refreshing' : 'Refresh data'}<span className="refresh-divider"/><span>{time(overview?.updated_at)}</span></button></div>
            <section className="market-strip">
              {[['NIFTY 50', 'NIFTY 50', 'NSEI'], ['BANK NIFTY', 'BANK NIFTY', 'BANK'], ['INDIA VIX', 'INDIA VIX', 'VIX']].map(([key, name, tag]) => {
                const index = n(name)
                return <div className="index-card" key={key}><div className="index-top"><span>{key}</span><span className={`index-tag ${index?.status !== 'good' ? 'stale-tag' : ''}`}>{index?.status === 'good' ? tag : index?.status === 'stale' ? 'STALE' : index?.status === 'insufficient' ? 'LIMITED' : 'NO DATA'}</span></div><div className="index-value">{index?.price != null ? index.price.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—'}</div><div className={`index-change ${index?.change_percent == null ? 'neutral' : index.change_percent >= 0 ? 'positive' : 'negative'}`}>{index?.change_percent == null ? 'Awaiting provider data' : <>{index.change_percent >= 0 ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>} {percent(index.change_percent)} <span>today</span></>}</div></div>
              })}
              <div className="bias-card"><div className="bias-heading"><span className="bias-icon"><Compass size={15}/></span> MARKET BIAS <span className={`bias-label ${overview?.bias.toLowerCase() ?? ''}`}>{overview?.bias ?? '—'}</span></div><p>{overview?.bias_reason ?? 'Connecting to market data…'}</p>              <div className="bias-meta"><span>{overview?.data.quality === 'good' ? 'Based on fresh NIFTY 50 + BANK NIFTY bars' : 'Requires fresh NIFTY 50 + BANK NIFTY data'}</span></div></div>
            </section>
            <div className="section-heading opportunity-heading"><div><div className="section-title-row"><h2>{tab === 'Watchlist' ? 'NSE liquid watchlist' : "Today's opportunities"}</h2><span className="count-pill">{displayItems.length} scanned</span><span className="freshness-label"><span className="status-dot"/>{overview?.data.quality === 'good' ? 'Provider bars fresh' : 'Awaiting fresh data'}</span></div><p>Ranked by a transparent technical score; liquidity and news data are unavailable in this MVP.</p></div><button className="text-button" onClick={() => setTab('Watchlist')}>View watchlist <ArrowUpRight size={14}/></button></div>
            <section className="opportunity-layout">
              <div className="opportunity-list">
                <div className="table-header"><span>STOCK</span><span>LAST PRICE</span><span>CHANGE</span><span>SETUP</span><span>ENTRY ZONE</span><span>STOP LOSS</span><span>R:R</span><span/></div>
                {loading && !displayItems.length ? <div className="loading-state"><span className="loader"/> Fetching provider data. This may take a moment…</div> : displayItems.map((item, index) => <OpportunityRow key={item.symbol} item={item} rank={index + 1} selected={selected?.symbol === item.symbol} onSelect={() => setSelected(item)} onAccept={() => void acceptTrade(item)}/>)}
                {!loading && !displayItems.length && <div className="empty-state">No universe data returned yet. Try refreshing when the data provider is reachable.</div>}
                <div className="table-footer"><span><span className="status-dot"/>{opportunities.length ? `Scanned ${opportunities.length} liquid names` : 'Scanner waiting for market data'}</span><span>Provider · Yahoo Finance <Clock3 size={12}/> {time(overview?.updated_at)}</span></div>
              </div>
              <aside className="setup-card">
                <div className="setup-card-header"><div><span className="live-eyebrow"><span className="status-dot"/> SELECTED SETUP</span><h3>{selected?.symbol.replace('.NS', '') ?? '—'} <small>NSE</small></h3><p>{selected?.company ?? 'Select a candidate to inspect'}</p></div><button className="more-button" aria-label="More setup actions"><MoreHorizontal size={18}/></button></div>
                <div className="setup-direction-row"><span className={`signal-badge ${(selected?.signal.direction ?? 'WAIT').toLowerCase()}`}>{selected?.signal.direction === 'BUY' ? <TrendingUp size={14}/> : selected?.signal.direction === 'SELL' ? <TrendingDown size={14}/> : <Activity size={14}/>} {selected?.signal.direction ?? 'WAIT'}</span><span className="setup-status">{selected?.signal.enabled ? 'Setup available' : 'No trade'}</span><span className="opportunity-score">OPPORTUNITY SCORE <b>{selected?.opportunity_score ?? '—'}<small>/100</small></b></span></div>
                <div className="timeframe-row">{['5m', '15m', '30m', '1h', '1d'].map(frame => <span key={frame}><small>{frame}</small><b className={(selected?.timeframe_trend[frame] ?? 'Unavailable').toLowerCase()}>{selected?.timeframe_trend[frame] ?? '—'}</b></span>)}</div>
                <div className="price-chart-heading"><div><span>LAST TRADED</span><b>{money(selected?.price)}</b></div><span className={selected?.change_percent != null && selected.change_percent >= 0 ? 'positive' : 'negative'}>{percent(selected?.change_percent)}</span><span className="chart-timeframe">5m <ChevronDown size={12}/></span></div>
                <div className="chart-wrap"><MarketChart selected={selected}/></div>
                <div className="chart-legend"><span><i className="legend-candle"/>Price</span><span><i className="legend-volume"/>Volume</span><span><i className="legend-ema"/>EMA20</span><span><i className="legend-ema50"/>EMA50</span><span><i className="legend-ema100"/>EMA100</span><span><i className="legend-ema200"/>EMA200</span><span><i className="legend-vwap"/>VWAP</span></div>
                <div className="setup-levels"><div><span>ENTRY ZONE</span><b>{selected?.signal.entry_low ? `${money(selected.signal.entry_low)} – ${money(selected.signal.entry_high)}` : '—'}</b></div><div><span>STOP LOSS</span><b className="level-stop">{money(selected?.signal.stop_loss)}</b></div><div><span>TARGETS 1 / 2 / 3</span><b className="level-target">{selected?.signal.targets.length ? selected.signal.targets.map(level => money(level)).join(' / ') : '—'}</b></div><div><span>RISK / REWARD (T2)</span><b>{selected?.signal.risk_reward ? `1 : ${selected.signal.risk_reward}` : '—'}</b></div></div>
                <div className="setup-reason"><span className="reason-icon"><Sparkles size={13}/></span><p>{selected?.signal.reason ?? 'Select a stock for setup analysis.'}</p></div>
                <div className="setup-probability"><div><span>HISTORICAL WIN FREQUENCY</span><b>{selected?.signal.probability == null ? 'Not enough evidence' : `${(selected.signal.probability * 100).toFixed(0)}%`}</b></div><span>{selected?.signal.sample_size ?? 0} comparable setups · raw frequency, not calibrated</span></div>
                <div className="setup-actions"><button className="paper-accept" disabled={!selected?.signal.enabled} onClick={() => selected && void acceptTrade(selected)}><Plus size={15}/> Accept paper trade</button><span><ShieldCheck size={13}/> No real order will be placed</span></div>
                {selected && <div className="risk-note">Size: {selected.signal.quantity ? `${selected.signal.quantity} shares` : '—'} · Max risk: {money(selected.signal.max_risk_inr, 0)}</div>}
              </aside>
            </section>
            <section className="below-grid">
              <div className="panel"><div className="panel-heading"><div><h3>Market headlines</h3><p>News coverage is not configured</p></div><button className="panel-menu" aria-label="News options"><MoreHorizontal size={18}/></button></div><div className="news-empty"><div className="news-empty-icon"><FileChartColumnIncreasing size={18}/></div><div><b>No licensed news source connected</b><span>Headlines and sentiment are intentionally left blank until a permitted feed is configured.</span></div></div><div className="news-source"><span>News sentiment</span><b>Unavailable</b></div></div>
              <div className="panel"><div className="panel-heading"><div><h3>Paper journal</h3><p>Your decisions, tracked without risk</p></div><button className="text-button" onClick={() => setTab('Paper journal')}>View all <ArrowUpRight size={14}/></button></div>{trades.length ? <div className="journal-list">{trades.slice(0, 3).map(trade => <div className="journal-row" key={trade.id}><div className={`mini-direction ${trade.direction.toLowerCase()}`}>{trade.direction === 'BUY' ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>}</div><div className="journal-name"><b>{trade.symbol.replace('.NS', '')}</b><span>{trade.direction} · {trade.quantity} shares</span></div><div className="journal-result"><b className={trade.pnl == null ? '' : trade.pnl >= 0 ? 'positive' : 'negative'}>{trade.pnl == null ? 'Open' : money(trade.pnl, 0)}</b><span>{trade.status === 'open' ? <button className="close-trade" onClick={() => void closeTrade(trade)}>Close</button> : trade.status}</span></div></div>)}</div> : <div className="journal-empty"><span>No paper trades yet.</span><span>Accept a live-validated setup to start your journal.</span></div>}<div className="journal-footer"><span>Closed trades</span><b>{performance?.closed_trades ?? 0}</b><span>Win rate</span><b>{performance?.win_rate == null ? '—' : `${(performance.win_rate * 100).toFixed(0)}%`}</b><span>Net P&L</span><b className={(performance?.net_pnl ?? 0) >= 0 ? 'positive' : 'negative'}>{money(performance?.net_pnl, 0)}</b></div></div>
            </section>
            <footer className="disclaimer"><ShieldCheck size={14}/><span>Decision support only. Probabilities are historical frequencies, not guarantees. Data may be delayed; verify independently. No broker execution.</span><button>Read risk disclosure <ExternalLink size={12}/></button></footer>
          </> : tab === 'Paper journal' ? <JournalPage trades={trades} performance={performance} onClose={closeTrade}/> : tab === 'Backtest' ? <BacktestPage symbols={universe.map(item => item.symbol)} initialCapital={settings?.paper_capital_inr ?? 100_000}/> : <PlaceholderPage tab={tab}/>}
        </div>
      </main>
    </div>
  )
}

function OpportunityRow({ item, rank, selected, onSelect, onAccept }: { item: Opportunity; rank: number; selected: boolean; onSelect: () => void; onAccept: () => void }) {
  const signal = item.signal
  return <div className={`opportunity-row ${selected ? 'row-selected' : ''}`} onClick={onSelect} role="button" tabIndex={0} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') onSelect() }}>
    <div className="stock-cell"><span className="stock-rank">{String(rank).padStart(2, '0')}</span><div className="stock-monogram">{item.symbol.replace('.NS', '').slice(0, 2)}</div><div className="stock-name"><b>{item.symbol.replace('.NS', '')}</b><span>{item.company} · score {item.opportunity_score ?? '—'}</span></div></div>
    <b className="row-price">{money(item.price)}</b>
    <span className={`row-change ${item.change_percent != null && item.change_percent >= 0 ? 'positive' : 'negative'}`}>{percent(item.change_percent)}</span>
    <span className={`row-signal ${signal.direction.toLowerCase()}`}>{signal.direction === 'BUY' ? <TrendingUp size={13}/> : signal.direction === 'SELL' ? <TrendingDown size={13}/> : <Activity size={13}/>} {signal.direction}</span>
    <span className="row-level">{signal.entry_low ? money(signal.entry_low) : '—'}</span><span className="row-level stop-value">{money(signal.stop_loss)}</span><span className="row-rr">{signal.risk_reward ? `1:${signal.risk_reward}` : '—'}</span>
    <button className="row-action" onClick={event => { event.stopPropagation(); if (signal.enabled) onAccept() }} disabled={!signal.enabled} aria-label="Accept paper trade"><Plus size={16}/></button>
    <div className="row-reason">{item.data.quality !== 'good' ? item.data.message : signal.reason}</div>
  </div>
}

function JournalPage({ trades, performance, onClose }: { trades: PaperTrade[]; performance: Performance | null; onClose: (trade: PaperTrade) => void }) {
  return <><div className="page-subheader"><div><div className="eyebrow"><span className="eyebrow-dot"/> PERSONAL PERFORMANCE</div><h1>Paper journal <span className="paper-pill"><ShieldCheck size={12}/> PAPER MODE</span></h1><p className="welcome-sub">A transparent record of your decisions. Separate from model outcomes.</p></div></div><div className="performance-cards"><Metric label="TOTAL PAPER TRADES" value={String(trades.length)} icon={<BookOpen size={16}/>} /><Metric label="WIN RATE" value={performance?.win_rate == null ? '—' : `${(performance.win_rate * 100).toFixed(1)}%`} icon={<TrendingUp size={16}/>} /><Metric label="NET P&L" value={money(performance?.net_pnl, 0)} icon={<Activity size={16}/>} /><Metric label="PROFIT FACTOR" value={performance?.profit_factor == null ? '—' : performance.profit_factor.toFixed(2)} icon={<FileChartColumnIncreasing size={16}/>} /></div><div className="panel journal-table-panel"><div className="panel-heading"><div><h3>Trade history</h3><p>{trades.length} recorded paper decisions</p></div><span className="journal-mode"><ShieldCheck size={13}/> Paper trading only</span></div>{trades.length ? <div className="trade-table"><div className="trade-table-head"><span>STOCK / DATE</span><span>DIRECTION</span><span>ENTRY / EXIT</span><span>QUANTITY</span><span>STATUS</span><span>NET P&L</span><span/></div>{trades.map(trade => <div className="trade-table-row" key={trade.id}><div><b>{trade.symbol.replace('.NS', '')}</b><span>{new Date(trade.created_at).toLocaleString('en-IN')}</span></div><span className={`row-signal ${trade.direction.toLowerCase()}`}>{trade.direction}</span><span>{money(trade.entry)} / {money(trade.exit_price)}</span><span>{trade.quantity}</span><span className={`trade-status ${trade.status}`}>{trade.status}</span><b className={trade.pnl == null ? '' : trade.pnl >= 0 ? 'positive' : 'negative'}>{money(trade.pnl, 0)}</b>{trade.status === 'open' && <button className="close-trade" onClick={() => onClose(trade)}>Close trade</button>}</div>)}</div> : <div className="journal-blank"><BookOpen size={23}/><b>Your journal starts with your first paper trade</b><span>Accept an enabled signal from the overview to record an entry.</span></div>}</div><div className="disclaimer"><ShieldCheck size={14}/><span>Paper results exclude brokerage, slippage, taxes, and live execution effects.</span></div></>
}

function Metric({ label, value, icon }: { label: string; value: string; icon: ReactNode }) {
  return <div className="metric-card"><div className="metric-label">{label}<span>{icon}</span></div><b>{value}</b><small>Paper performance only</small></div>
}

function BacktestPage({ symbols, initialCapital }: { symbols: string[]; initialCapital: number }) {
  const [symbol, setSymbol] = useState(symbols[0] ?? 'RELIANCE.NS')
  const [start, setStart] = useState(() => indiaDate(new Date(Date.now() - 30 * 86_400_000)))
  const [end, setEnd] = useState(() => indiaDate(new Date()))
  const [capital, setCapital] = useState(initialCapital)
  const [risk, setRisk] = useState(0.5)
  const [brokerage, setBrokerage] = useState(0.03)
  const [slippage, setSlippage] = useState(0.02)
  const [result, setResult] = useState<BacktestResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!symbols.length) return
    setSymbol(current => symbols.includes(current) ? current : symbols[0])
  }, [symbols])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setResult(null)
    try {
      setResult(await api.backtest({
        symbol, start, end, initial_capital: capital, risk_percent: risk,
        brokerage_percent: brokerage, slippage_percent: slippage,
      }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Backtest could not be completed.')
    } finally {
      setLoading(false)
    }
  }

  return <><div className="page-subheader"><div><div className="eyebrow"><span className="eyebrow-dot"/> HISTORICAL SIMULATION</div><h1>Strategy backtest</h1><p className="welcome-sub">Fixed EMA/VWAP rules · 15-minute bars · paper simulation only.</p></div></div><div className="backtest-layout"><form className="panel backtest-form" onSubmit={event => void submit(event)}><div className="panel-heading"><div><h3>Test parameters</h3><p>Historical provider data is limited to approximately 60 days.</p></div></div><label>STOCK<select value={symbol} onChange={event => setSymbol(event.target.value)}>{(symbols.length ? symbols : ['RELIANCE.NS']).map(item => <option key={item} value={item}>{item.replace('.NS', '')}</option>)}</select></label><div className="form-two"><label>START DATE<input required type="date" value={start} max={end} onChange={event => setStart(event.target.value)}/></label><label>END DATE<input required type="date" value={end} min={start} max={indiaDate(new Date())} onChange={event => setEnd(event.target.value)}/></label></div><div className="form-two"><label>INITIAL CAPITAL (₹)<input type="number" min="1000" step="1000" value={capital} onChange={event => setCapital(Number(event.target.value))}/></label><label>RISK PER TRADE (%)<input type="number" min=".1" max="5" step=".1" value={risk} onChange={event => setRisk(Number(event.target.value))}/></label></div><div className="form-two"><label>BROKERAGE ESTIMATE (%)<input type="number" min="0" max="1" step=".01" value={brokerage} onChange={event => setBrokerage(Number(event.target.value))}/></label><label>SLIPPAGE ESTIMATE (%)<input type="number" min="0" max="1" step=".01" value={slippage} onChange={event => setSlippage(Number(event.target.value))}/></label></div><button className="paper-accept backtest-submit" disabled={loading}>{loading ? <><RefreshCw size={14} className="spin"/> Running simulation…</> : <><Activity size={14}/> Run backtest</>}</button>{error && <div className="backtest-error">{error}</div>}<div className="backtest-warning"><ShieldCheck size={15}/><span>Fixed, unoptimized rules. Results use historical provider bars and exclude taxes. No future information is used to form entry features.</span></div></form><div className="panel backtest-results">{result ? <><div className="panel-heading"><div><h3>{result.symbol.replace('.NS', '')} · {result.timeframe} results</h3><p>{new Date(result.date_range.start).toLocaleDateString('en-IN')} — {new Date(result.date_range.end).toLocaleDateString('en-IN')} · data source may be delayed</p></div><span className="journal-mode"><ShieldCheck size={13}/> Simulation</span></div><div className="performance-cards backtest-metrics"><Metric label="TOTAL TRADES" value={String(result.trades)} icon={<BookOpen size={15}/>} /><Metric label="WIN RATE" value={result.win_rate == null ? '—' : `${(result.win_rate * 100).toFixed(1)}%`} icon={<TrendingUp size={15}/>} /><Metric label="TOTAL RETURN" value={percent(result.total_return * 100)} icon={<Activity size={15}/>} /><Metric label="MAX DRAWDOWN" value={`${(result.max_drawdown * 100).toFixed(1)}%`} icon={<TrendingDown size={15}/>} /></div><EquityCurve values={result.equity_curve}/><div className="backtest-stat-grid"><span>Profit factor <b>{result.profit_factor?.toFixed(2) ?? '—'}</b></span><span>Expectancy <b>{money(result.expectancy, 0)}</b></span><span>Average win <b>{money(result.average_profit, 0)}</b></span><span>Average loss <b>{money(result.average_loss, 0)}</b></span><span>Per-trade Sharpe <b>{result.sharpe?.toFixed(2) ?? '—'}</b></span><span>Final equity <b>{money(result.final_equity, 0)}</b></span></div><p className="validation-note">{result.validation_note}</p></> : <div className="journal-blank"><FileChartColumnIncreasing size={25}/><b>Backtest results appear here</b><span>Choose a liquid symbol and date range, then run the fixed-rule simulation.</span></div>}</div></div><div className="disclaimer"><ShieldCheck size={14}/><span>Backtest ≠ live performance. Past results are not predictive. Provider history, costs, and bar-based fills are approximations.</span></div></>
}

function EquityCurve({ values }: { values: BacktestResult['equity_curve'] }) {
  if (values.length < 2) return <div className="equity-empty">Not enough completed trades to draw an equity curve.</div>
  const min = Math.min(...values.map(item => item.equity))
  const max = Math.max(...values.map(item => item.equity))
  const span = max - min || 1
  const points = values.map((item, index) => `${(index / (values.length - 1)) * 100},${92 - ((item.equity - min) / span) * 80}`).join(' ')
  return <div className="equity-chart"><div><b>Equity curve</b><span>{money(max, 0)} high · {money(min, 0)} low</span></div><svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points={points} fill="none" stroke="#6c77d0" strokeWidth="1.5" vectorEffect="non-scaling-stroke"/></svg></div>
}

function PlaceholderPage({ tab }: { tab: Tab }) {
  return <div className="coming-soon"><div className="coming-icon">{tab === 'Model health' ? <Activity size={24}/> : <SlidersHorizontal size={24}/>}</div><div className="eyebrow"><span className="eyebrow-dot"/> MVP ROADMAP</div><h1>{tab}</h1><p>No trained or calibrated machine-learning model is shipped in this MVP. Probabilities are withheld until enough historical analogues are available.</p><div className="roadmap-tag"><Clock3 size={14}/> Not yet implemented</div><div className="coming-note"><ShieldCheck size={16}/><span>Nothing is simulated or presented as completed performance. This section will become available when its data and validation requirements are met.</span></div><a href="/api/docs" target="_blank" rel="noreferrer">Explore the API documentation <ExternalLink size={14}/></a></div>
}

export default App
