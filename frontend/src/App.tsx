import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUpRight, Bell, BookOpen, CalendarDays, ChevronDown, CircleHelp, Moon, Sun,
  Clock3, Command, Compass, ExternalLink, FileChartColumnIncreasing,
  LayoutDashboard, LogOut, Maximize2, Menu, Minimize2, MoreHorizontal, Plus, RefreshCw, Search, Settings2, ShieldCheck,
  SlidersHorizontal, Sparkles, TrendingDown, TrendingUp, X,
} from 'lucide-react'
import { api } from './api'
import type { BacktestResult } from './api'
import AuthPage from './AuthPage'
import { supabase } from './auth'
import MarketChart from './MarketChart'
import type { Opportunity, Overview, PaperEvaluation, PaperEvaluationMetric, PaperTrade, Performance, RiskSettings, StrategyReview } from './types'
import type { User } from '@supabase/supabase-js'
import './evaluation.css'
import './model-health.css'
import './pnl-calendar.css'
import './charges.css'
import './dark-mode.css'
import './chart-expand.css'

type Tab = 'Overview' | 'Watchlist' | 'Paper journal' | 'Backtest' | 'Model health' | 'Settings'

const money = (value: number | null | undefined, decimals = 2) =>
  value == null ? '—' : `₹${value.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`
const percent = (value: number | null | undefined) => value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
const time = (value: string | null | undefined) => value ? new Date(value).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }) : '—'
const indiaDate = (date: Date) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(date)

function App() {
  const [tab, setTab] = useState<Tab>('Overview')
  const [darkMode, setDarkMode] = useState(() => (
    window.localStorage.getItem('intradaypilot-theme')
    ?? window.localStorage.getItem('marketdesk-theme')
  ) === 'dark')
  const [chartExpanded, setChartExpanded] = useState(false)
  const [authUser, setAuthUser] = useState<User | null>(null)
  const [authReady, setAuthReady] = useState(false)
  const [overview, setOverview] = useState<Overview | null>(null)
  const [settings, setSettings] = useState<RiskSettings | null>(null)
  const [opportunities, setOpportunities] = useState<Opportunity[]>([])
  const [universe, setUniverse] = useState<{ symbol: string; company: string }[]>([])
  const [trades, setTrades] = useState<PaperTrade[]>([])
  const [performance, setPerformance] = useState<Performance | null>(null)
  const [evaluation, setEvaluation] = useState<PaperEvaluation | null>(null)
  const [strategyReview, setStrategyReview] = useState<StrategyReview | null>(null)
  const [strategyReviewError, setStrategyReviewError] = useState('')
  const [autoPaperStatus, setAutoPaperStatus] = useState<string | null>(null)
  const [selected, setSelected] = useState<Opportunity | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [mobileNav, setMobileNav] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const [pnlCalendarOpen, setPnlCalendarOpen] = useState(false)
  const authUserId = useRef<string | null>(null)
  const searchInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    window.localStorage.setItem('intradaypilot-theme', darkMode ? 'dark' : 'light')
    window.localStorage.removeItem('marketdesk-theme')
  }, [darkMode])

  useEffect(() => {
    if (!supabase) {
      setAuthReady(true)
      return
    }
    let mounted = true
    const applySession = (user: User | null) => {
      if (authUserId.current !== user?.id) {
        authUserId.current = user?.id ?? null
        setTrades([])
        setPerformance(null)
        setStrategyReview(null)
        setStrategyReviewError('')
        setAutoPaperStatus(null)
        setSettings(null)
        setOpportunities([])
        setSelected(null)
        setLoading(true)
      }
      setAuthUser(user)
    }
    void supabase.auth.getSession().then(({ data }) => {
      if (mounted) {
        applySession(data.session?.user ?? null)
        setAuthReady(true)
      }
    }).catch(() => { if (mounted) setAuthReady(true) })
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      applySession(session?.user ?? null)
      setAuthReady(true)
    })
    return () => { mounted = false; subscription.unsubscribe() }
  }, [])

  const refresh = useCallback(async (manual = false) => {
    if (manual) setRefreshing(true)
    setError('')
    const requests = [
      ['market overview', api.overview().then(setOverview)],
      ['signal scan', api.opportunities().then(scan => {
        setOpportunities(scan.opportunities)
        setAutoPaperStatus(scan.auto_paper_status ?? scan.auto_paper_pause_reason)
        setSelected(current => scan.opportunities.find(item => item.symbol === current?.symbol) ?? scan.opportunities[0] ?? null)
      })],
      ['paper journal', api.trades().then(setTrades)],
      ['performance', api.performance().then(setPerformance)],
      ['watchlist', api.universe().then(setUniverse)],
      ['risk settings', api.settings().then(setSettings)],
      ['paper evaluation', api.evaluation().then(setEvaluation)],
      ['strategy review', api.strategyReview().then(setStrategyReview)],
    ] as const
    const outcomes = await Promise.allSettled(requests.map(([, request]) => request))
    const failures = outcomes.flatMap((result, index) => result.status === 'rejected'
      ? [`${requests[index][0]}: ${result.reason instanceof Error ? result.reason.message : 'request failed'}`]
      : [])
    if (failures.length) {
      const health = await api.health().catch(() => null)
      if (health && !health.supabase_auth_configured) {
        setError('The backend is running, but Supabase is not configured for authentication and the journal. Add SUPABASE_URL and SUPABASE_ANON_KEY to the Vercel project environment, then redeploy.')
      } else if (!health) {
        setError(`${failures.join(' · ')} · The API health check also failed; verify the Vercel backend deployment and function logs.`)
      } else {
        setError(failures.join(' · '))
      }
    }
    setLoading(false)
    setRefreshing(false)
  }, [])

  useEffect(() => {
    if (!authReady || !authUser) return
    void refresh()
    const timer = window.setInterval(() => { void refresh() }, 60_000)
    return () => window.clearInterval(timer)
  }, [authReady, authUser, refresh])

  useEffect(() => {
    if (!authUser || tab !== 'Model health') return
    let active = true
    setStrategyReviewError('')
    void api.strategyReview().then(review => {
      if (active) setStrategyReview(review)
    }).catch(error => {
      if (active) {
        setStrategyReviewError(error instanceof Error ? error.message : 'Strategy review could not be loaded.')
      }
    })
    return () => { active = false }
  }, [authUser, tab])

  useEffect(() => {
    function handleShortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen(true)
        setNotificationsOpen(false)
      }
      if (event.key === 'Escape') {
        setSearchOpen(false)
        setNotificationsOpen(false)
        setPnlCalendarOpen(false)
      }
    }
    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [])

  useEffect(() => {
    if (searchOpen) searchInput.current?.focus()
    else setSearchQuery('')
  }, [searchOpen])

  const activeTrades = useMemo(() => trades.filter(trade => trade.status === 'open'), [trades])
  const searchResults = useMemo(() => {
    const query = searchQuery.trim().toLowerCase()
    const searchable = universe.length ? universe : opportunities.map(({ symbol, company }) => ({ symbol, company }))
    return searchable.filter(item => !query
      || item.symbol.toLowerCase().includes(query)
      || item.company.toLowerCase().includes(query))
  }, [searchQuery, universe, opportunities])
  const enabledSignals = useMemo(
    () => opportunities.filter(item => item.signal.enabled).length,
    [opportunities],
  )
  const dailyRealizedPnl = useMemo(() => {
    const totals = new Map<string, { pnl: number; count: number }>()
    for (const trade of trades) {
      if (trade.status === 'open' || trade.closed_at == null || trade.pnl == null || !Number.isFinite(trade.pnl)) continue
      const closedAt = new Date(trade.closed_at)
      if (Number.isNaN(closedAt.getTime())) continue
      const day = indiaDate(closedAt)
      const total = totals.get(day) ?? { pnl: 0, count: 0 }
      total.pnl += trade.pnl
      total.count += 1
      totals.set(day, total)
    }
    return totals
  }, [trades])
  const todayPnl = dailyRealizedPnl.get(indiaDate(new Date()))?.pnl ?? 0
  const stockName = (symbol: string) => opportunities.find(item => item.symbol === symbol)?.company ?? symbol.replace('.NS', '')

  function selectSearchResult(symbol: string) {
    const item = opportunities.find(opportunity => opportunity.symbol === symbol)
    if (!item) {
      setError('Analysis for this watchlist symbol is not available yet. Refresh market data and try again.')
      setSearchOpen(false)
      return
    }
    setSelected(item)
    setTab('Watchlist')
    setSearchOpen(false)
  }

  async function acceptTrade(item: Opportunity) {
    const signal = item.signal
    if (!signal.enabled || signal.direction === 'WAIT' || !signal.entry_low || !signal.stop_loss || signal.targets.length < 3 || !signal.quantity) return
    try {
      await api.openTrade({
        symbol: item.symbol, direction: signal.direction, entry: item.price ?? signal.entry_low,
        stop_loss: signal.stop_loss, target_one: signal.targets[0], target: signal.targets[2], quantity: signal.quantity,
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
    { name: 'Settings', icon: Settings2 },
  ]
  const displayItems = tab === 'Watchlist' ? opportunities : opportunities.slice(0, 5)
  const n = (symbol: string) => overview?.indices.find(index => index.name === symbol)

  if (!authReady) return <main className="auth-shell"><div className="auth-loading"><span className="loader"/> Checking your sign-in…</div></main>
  if (!authUser) return <AuthPage/>

  async function signOut() {
    if (!supabase) return
    const { error: signOutError } = await supabase.auth.signOut()
    if (signOutError) setError('Could not sign out. Please try again.')
  }

  return (
    <div className="app-shell" data-theme={darkMode ? 'dark' : 'light'}>
      <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
        <div className="brand"><div className="brand-mark"><span /><span /><span /></div><div className="brand-copy"><b>IntradayPilot</b><small>INTRADAY INTELLIGENCE</small></div><button className="icon-button mobile-close" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={18}/></button></div>
        <div className="workspace-switch"><div className="workspace-avatar">P</div><div><b>Personal workspace</b><small>Paper trading</small></div><ChevronDown size={15}/></div>
        <div className="nav-label">WORKSPACE</div>
        <nav className="main-nav">{nav.map(item => <button className={`nav-item ${tab === item.name ? 'active' : ''}`} key={item.name} onClick={() => { setTab(item.name); setMobileNav(false) }}><item.icon size={17} strokeWidth={1.8}/><span>{item.name}</span>{item.badge && <em>{item.badge}</em>}{tab === item.name && <i/>}</button>)}</nav>
        <div className="nav-label market-label">MARKET</div>
        <button className={`nav-item muted-nav ${tab === 'Watchlist' ? 'active' : ''}`} onClick={() => { setTab('Watchlist'); setMobileNav(false) }}><TrendingUp size={17} strokeWidth={1.8}/><span>NSE equities</span><span className="live-dot"/></button>
        <div className="sidebar-bottom"><div className="risk-card"><div className="risk-card-top"><ShieldCheck size={16}/><span>Risk guardrails</span><span className="guard-live">ON</span></div><p>Paper only · no broker connected</p><div className="risk-divider"/><div className="risk-stat"><span>Risk per trade</span><b>{settings?.paper_risk_percent ?? '—'}% <ChevronDown size={13}/></b></div><div className="risk-stat"><span>Daily remaining</span><b>{money(settings?.daily_allocation_remaining_inr, 0)}</b></div></div><a className="help-link" href="/api/docs" target="_blank" rel="noreferrer"><CircleHelp size={16}/> Help & documentation <ExternalLink size={13}/></a><div className="profile-row"><div className="profile-avatar">{(authUser.email ?? 'U').slice(0, 1).toUpperCase()}</div><div><b>{authUser.email}</b><small>Private account</small></div><button className="signout-button" onClick={() => void signOut()} aria-label="Sign out" title="Sign out"><LogOut size={15}/></button></div></div>
      </aside>
      {mobileNav && <button className="mobile-scrim" onClick={() => setMobileNav(false)} aria-label="Close navigation"/>}
      <main className="main-area">
        <header className="topbar"><div className="crumbs"><button className="icon-button menu-button" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={19}/></button><span>Workspace</span><span className="crumb-slash">/</span><b>{tab}</b></div><div className="top-actions"><div className={`connection ${overview?.data.quality === 'good' ? 'connected' : ''}`}><span className="status-dot"/>{overview?.data.quality === 'good' ? 'Data connected' : 'Data unavailable'}</div><PnlCalendarToggle todayPnl={todayPnl} dailyPnl={dailyRealizedPnl} open={pnlCalendarOpen} onToggle={() => { setPnlCalendarOpen(open => !open); setNotificationsOpen(false); setSearchOpen(false) }}/><button className="icon-button theme-toggle" type="button" aria-label={darkMode ? 'Switch to light mode' : 'Switch to dark mode'} aria-pressed={darkMode} title={darkMode ? 'Switch to light mode' : 'Switch to dark mode'} onClick={() => setDarkMode(mode => !mode)}>{darkMode ? <Sun size={17}/> : <Moon size={17}/>}</button><button className="icon-button search-button" aria-label="Search watchlist" aria-haspopup="dialog" onClick={() => { setSearchOpen(true); setNotificationsOpen(false); setPnlCalendarOpen(false) }}><Search size={17}/><kbd><Command size={11}/> K</kbd></button><button className="icon-button top-bell" aria-label="Notifications" aria-expanded={notificationsOpen} onClick={() => { setNotificationsOpen(open => !open); setSearchOpen(false); setPnlCalendarOpen(false) }}><Bell size={17}/><span/></button><div className="top-avatar" aria-label="Signed in account">{(authUser.email ?? 'U').slice(0, 1).toUpperCase()}</div>{notificationsOpen && <div className="notification-popover" role="status"><b>IntradayPilot status</b><p>{overview?.data.quality === 'good' ? 'Market data is fresh.' : overview?.data.message ?? 'Waiting for market data.'}</p><p>{enabledSignals ? `${enabledSignals} enabled paper setup${enabledSignals === 1 ? '' : 's'} available.` : 'No paper setups currently meet all signal checks.'}</p><button onClick={() => { setNotificationsOpen(false); void refresh(true) }}><RefreshCw size={13}/> Refresh data</button></div>}</div></header>
        {searchOpen && <div className="search-overlay" onMouseDown={event => { if (event.target === event.currentTarget) setSearchOpen(false) }}>
          <section className="search-dialog" role="dialog" aria-modal="true" aria-labelledby="search-title">
            <div className="search-dialog-heading"><h2 id="search-title">Search NSE watchlist</h2><button className="icon-button" onClick={() => setSearchOpen(false)} aria-label="Close search"><X size={18}/></button></div>
            <label className="search-input-wrap"><Search size={17}/><input ref={searchInput} value={searchQuery} onChange={event => setSearchQuery(event.target.value)} placeholder="Search company or symbol…" /><kbd>ESC</kbd></label>
            <div className="search-results" role="listbox" aria-label="Watchlist results">
              {searchResults.map(item => {
                const opportunity = opportunities.find(candidate => candidate.symbol === item.symbol)
                return <button key={item.symbol} role="option" aria-selected={selected?.symbol === item.symbol} onClick={() => selectSearchResult(item.symbol)}>
                  <span><b>{item.symbol.replace('.NS', '')}</b><small>{item.company}</small></span>
                  <span className={`search-signal ${(opportunity?.signal.direction ?? 'WAIT').toLowerCase()}`}>{opportunity?.signal.direction ?? 'WAIT'}</span>
                </button>
              })}
              {!searchResults.length && <p className="search-empty">No watchlist symbols match “{searchQuery}”.</p>}
            </div>
            <div className="search-dialog-footer">Choose a symbol to view its setup · Ctrl/⌘ K to open · Esc to close</div>
          </section>
        </div>}
        <div className="page-content">
          {error && <div className="error-banner"><CircleHelp size={17}/><div><b>One or more dashboard services could not be reached.</b> {error} Verify the API connection; no signals are being fabricated.</div><button onClick={() => void refresh(true)}><RefreshCw size={14}/> Retry</button></div>}
          {notice && <div className="notice-banner">{notice}<button onClick={() => setNotice('')}><X size={14}/></button></div>}
          {autoPaperStatus && <div className="auto-paper-status" role="status"><ShieldCheck size={17}/><span>{autoPaperStatus}</span></div>}
          {tab === 'Overview' || tab === 'Watchlist' ? <>
            <div className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-dot"/> {new Intl.DateTimeFormat('en-IN', { weekday: 'long', day: '2-digit', month: 'long', year: 'numeric', timeZone: 'Asia/Kolkata' }).format(new Date()).toUpperCase()} <span className="market-open">NSE · INDICATIVE DATA</span></div><h1>{tab === 'Watchlist' ? 'Market watchlist' : 'IntradayPilot, at a glance'} <span className="wave">✳</span></h1><p className="welcome-sub">{tab === 'Watchlist' ? 'Track the liquid names in your intraday universe.' : 'Your market, scanned and in focus.'} <span className="paper-pill"><ShieldCheck size={12}/> PAPER MODE</span></p></div><button className="refresh-button" onClick={() => void refresh(true)} disabled={refreshing}><RefreshCw size={14} className={refreshing ? 'spin' : ''}/>{refreshing ? 'Refreshing' : 'Refresh data'}<span className="refresh-divider"/><span>{time(overview?.updated_at)}</span></button></div>
            <section className="market-strip">
              {[['NIFTY 50', 'NIFTY 50', 'NSEI'], ['BANK NIFTY', 'BANK NIFTY', 'BANK'], ['INDIA VIX', 'INDIA VIX', 'VIX']].map(([key, name, tag]) => {
                const index = n(name)
                return <div className="index-card" key={key}><div className="index-top"><span>{key}</span><span className={`index-tag ${index?.status !== 'good' ? 'stale-tag' : ''}`}>{index?.status === 'good' ? tag : index?.status === 'stale' ? 'STALE' : index?.status === 'insufficient' ? 'LIMITED' : 'NO DATA'}</span></div><div className="index-value">{index?.price != null ? index.price.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—'}</div><div className={`index-change ${index?.change_percent == null ? 'neutral' : index.change_percent >= 0 ? 'positive' : 'negative'}`}>{index?.change_percent == null ? 'Awaiting provider data' : <>{index.change_percent >= 0 ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>} {percent(index.change_percent)} <span>today</span></>}</div></div>
              })}
              <div className="bias-card"><div className="bias-heading"><span className="bias-icon"><Compass size={15}/></span> MARKET BIAS <span className={`bias-label ${overview?.bias.toLowerCase() ?? ''}`}>{overview?.bias ?? '—'}</span></div><p>{overview?.bias_reason ?? 'Connecting to market data…'}</p>              <div className="bias-meta"><span>{overview?.data.quality === 'good' ? 'Based on fresh NIFTY 50 + BANK NIFTY bars' : 'Requires fresh NIFTY 50 + BANK NIFTY data'}</span></div></div>
            </section>
            <section className="allocation-strip" aria-label="Daily paper allocation">
              <div><span>DAILY PAPER ALLOCATION · {settings?.trading_day ?? '—'} IST</span><b>{money(settings?.daily_allocation_inr, 0)}</b></div>
              <div><span>OPEN PAPER NOTIONAL USED</span><b>{money(settings?.daily_allocation_used_inr, 0)}</b></div>
              <div><span>AVAILABLE FOR NEW PAPER TRADES</span><b>{money(settings?.daily_allocation_remaining_inr, 0)}</b></div>
              <small>Open paper positions consume allocation; this is a sizing limit, not actual investment funds.</small>
            </section>
            <div className="section-heading opportunity-heading"><div><div className="section-title-row"><h2>{tab === 'Watchlist' ? 'NSE liquid watchlist' : "Today's opportunities"}</h2><span className="count-pill">{displayItems.length} scanned</span><span className="freshness-label"><span className="status-dot"/>{overview?.data.quality === 'good' ? 'Provider bars fresh' : 'Awaiting fresh data'}</span></div><p>Ranked by a transparent technical score; liquidity and news data are unavailable in this MVP.</p></div><button className="text-button" onClick={() => setTab('Watchlist')}>View watchlist <ArrowUpRight size={14}/></button></div>
            <section className={`opportunity-layout ${chartExpanded ? 'chart-expanded' : ''}`}>
              <div className="opportunity-list">
                <div className="table-header"><span>STOCK</span><span>LAST PRICE</span><span>CHANGE</span><span>SETUP</span><span>ENTRY ZONE</span><span>STOP LOSS</span><span>R:R</span><span/></div>
                {loading && !displayItems.length ? <div className="loading-state"><span className="loader"/> Fetching provider data. This may take a moment…</div> : displayItems.map((item, index) => <OpportunityRow key={item.symbol} item={item} rank={index + 1} selected={selected?.symbol === item.symbol} onSelect={() => setSelected(item)} onAccept={() => void acceptTrade(item)}/>)}
                {!loading && !displayItems.length && <div className="empty-state">No universe data returned yet. Try refreshing when the data provider is reachable.</div>}
                <div className="table-footer"><span><span className="status-dot"/>{opportunities.length ? `Scanned ${opportunities.length} liquid names` : 'Scanner waiting for market data'}</span><span>Provider · Yahoo Finance <Clock3 size={12}/> {time(overview?.updated_at)}</span></div>
              </div>
              <aside className="setup-card">
                <div className="setup-card-header"><div><span className="live-eyebrow"><span className="status-dot"/> SELECTED SETUP</span><h3>{selected?.symbol.replace('.NS', '') ?? '—'} <small>NSE</small></h3><p>{selected?.company ?? 'Select a candidate to inspect'}</p></div><button className="chart-expand-button" type="button" aria-label={chartExpanded ? 'Collapse selected setup' : 'Expand selected setup'} aria-expanded={chartExpanded} title={chartExpanded ? 'Collapse selected setup' : 'Expand selected setup'} onClick={() => setChartExpanded(expanded => !expanded)}>{chartExpanded ? <Minimize2 size={15}/> : <Maximize2 size={15}/>}<span>{chartExpanded ? 'Collapse chart' : 'Expand chart'}</span></button></div>
                <div className="setup-direction-row"><span className={`signal-badge ${(selected?.signal.direction ?? 'WAIT').toLowerCase()}`}>{selected?.signal.direction === 'BUY' ? <TrendingUp size={14}/> : selected?.signal.direction === 'SELL' ? <TrendingDown size={14}/> : <Activity size={14}/>} {selected?.signal.direction ?? 'WAIT'}</span><span className="setup-status">{selected?.signal.enabled ? 'Setup available' : 'No trade'}</span><span className="opportunity-score">OPPORTUNITY SCORE <b>{selected?.opportunity_score ?? '—'}<small>/100</small></b></span></div>
                <div className="timeframe-row">{['5m', '15m', '30m', '1h', '1d'].map(frame => <span key={frame}><small>{frame}</small><b className={(selected?.timeframe_trend[frame] ?? 'Unavailable').toLowerCase()}>{selected?.timeframe_trend[frame] ?? '—'}</b></span>)}</div>
                <div className="price-chart-heading"><div><span>LAST TRADED</span><b>{money(selected?.price)}</b></div><span className={selected?.change_percent != null && selected.change_percent >= 0 ? 'positive' : 'negative'}>{percent(selected?.change_percent)}</span><span className="chart-timeframe">5m <ChevronDown size={12}/></span></div>
                <div className="chart-wrap"><MarketChart selected={selected} darkMode={darkMode} expanded={chartExpanded}/></div>
                <div className="chart-legend"><span><i className="legend-candle"/>Price</span><span><i className="legend-volume"/>Volume</span><span><i className="legend-ema"/>EMA20</span><span><i className="legend-ema50"/>EMA50</span><span><i className="legend-ema100"/>EMA100</span><span><i className="legend-ema200"/>EMA200</span><span><i className="legend-vwap"/>VWAP</span></div>
                <div className="setup-levels"><div><span>ENTRY ZONE</span><b>{selected?.signal.entry_low ? `${money(selected.signal.entry_low)} – ${money(selected.signal.entry_high)}` : '—'}</b></div><div><span>STOP LOSS</span><b className="level-stop">{money(selected?.signal.stop_loss)}</b></div><div><span>TARGETS 1 / 2 / 3</span><b className="level-target">{selected?.signal.targets.length ? selected.signal.targets.map(level => money(level)).join(' / ') : '—'}</b></div><div><span>RISK / REWARD (T2)</span><b>{selected?.signal.risk_reward ? `1 : ${selected.signal.risk_reward}` : '—'}</b></div></div>
                <div className="setup-reason"><span className="reason-icon"><Sparkles size={13}/></span><p>{selected?.signal.reason ?? 'Select a stock for setup analysis.'}</p></div>
                <div className="setup-probability"><div><span>HISTORICAL WIN FREQUENCY</span><b>{selected?.signal.probability == null ? 'Not enough evidence' : `${(selected.signal.probability * 100).toFixed(0)}%`}</b></div><span>{selected?.signal.sample_size ?? 0} comparable setups · raw frequency, not calibrated{selected?.signal.expected_net_pnl_inr != null ? ` · conservative estimated net EV ${money(selected.signal.expected_net_pnl_inr)}` : ''}</span></div>
                {selected?.order_flow_proxy && <div className="setup-reason order-flow-proxy"><span className="reason-icon"><Activity size={13}/></span><p><b>Volume-flow proxy · {selected.order_flow_proxy.label}</b><br/>These are estimated OHLCV volume signals, not exchange bid/ask depth: {selected.order_flow_proxy.pressure}; 5-bar imbalance {selected.order_flow_proxy.volume_imbalance > 0 ? '+' : ''}{selected.order_flow_proxy.volume_imbalance.toFixed(2)}, RVOL {selected.order_flow_proxy.relative_volume.toFixed(2)}, VWAP {selected.order_flow_proxy.vwap_deviation_pct > 0 ? '+' : ''}{selected.order_flow_proxy.vwap_deviation_pct.toFixed(2)}%.</p></div>}
                <div className="setup-actions"><button className="paper-accept" disabled={!selected?.signal.enabled} onClick={() => selected && void acceptTrade(selected)}><Plus size={15}/> Accept paper trade</button><span><ShieldCheck size={13}/> No real order will be placed</span></div>
                {selected && <div className="risk-note">Size: {selected.signal.quantity ? `${selected.signal.quantity} shares` : '—'} · Max risk: {money(selected.signal.max_risk_inr, 0)}</div>}
              </aside>
            </section>
            <section className="below-grid">
              <div className="panel"><div className="panel-heading"><div><h3>Market headlines</h3><p>News coverage is not configured</p></div><button className="panel-menu" aria-label="News options"><MoreHorizontal size={18}/></button></div><div className="news-empty"><div className="news-empty-icon"><FileChartColumnIncreasing size={18}/></div><div><b>No licensed news source connected</b><span>Headlines and sentiment are intentionally left blank until a permitted feed is configured.</span></div></div><div className="news-source"><span>News sentiment</span><b>Unavailable</b></div></div>
              <div className="panel"><div className="panel-heading"><div><h3>Paper journal</h3><p>Your decisions, tracked without risk</p></div><button className="text-button" onClick={() => setTab('Paper journal')}>View all <ArrowUpRight size={14}/></button></div>{trades.length ? <div className="journal-list">{trades.slice(0, 3).map(trade => <div className="journal-row" key={trade.id}><div className={`mini-direction ${trade.direction.toLowerCase()}`}>{trade.direction === 'BUY' ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>}</div><div className="journal-name"><b>{trade.symbol.replace('.NS', '')}</b><span>{trade.is_automatic ? 'AUTO · ' : ''}{trade.direction} · {trade.quantity} shares</span></div><div className="journal-result"><b className={trade.pnl == null ? '' : trade.pnl >= 0 ? 'positive' : 'negative'}>{trade.pnl == null ? 'Open' : money(trade.pnl, 0)}</b><span>{trade.status === 'open' ? <button className="close-trade" onClick={() => void closeTrade(trade)}>Close</button> : trade.status}</span></div></div>)}</div> : <div className="journal-empty"><span>No paper trades yet.</span><span>Accept an enabled signal or enable automatic paper mode in Settings.</span></div>}<div className="journal-footer"><span>Closed trades</span><b>{performance?.closed_trades ?? 0}</b><span>Win rate</span><b>{performance?.win_rate == null ? '—' : `${(performance.win_rate * 100).toFixed(0)}%`}</b><span>Net P&L</span><b className={(performance?.net_pnl ?? 0) >= 0 ? 'positive' : 'negative'}>{money(performance?.net_pnl, 0)}</b></div></div>
            </section>
            <footer className="disclaimer"><ShieldCheck size={14}/><span>Decision support only. Probabilities are historical frequencies, not guarantees. Paper stops/targets are checked on completed provider bars while this app is active; no broker execution or guaranteed fills.</span><button>Read risk disclosure <ExternalLink size={12}/></button></footer>
          </> : tab === 'Paper journal' ? <JournalPage trades={trades} onClose={closeTrade}/> : tab === 'Backtest' ? <BacktestPage symbols={universe.map(item => item.symbol)} initialCapital={settings?.paper_capital_inr ?? 100_000} initialRisk={settings?.paper_risk_percent ?? 0.5}/> : tab === 'Model health' ? <EvaluationPage evaluation={evaluation} review={strategyReview} reviewError={strategyReviewError} opportunities={opportunities}/> : tab === 'Settings' ? <SettingsPage settings={settings} onSave={async value => { const updated = await api.saveSettings(value); setSettings(updated); await refresh(); setNotice('Personal risk settings saved.'); window.setTimeout(() => setNotice(''), 3000) }}/> : <PlaceholderPage tab={tab}/>}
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

function PnlCalendarToggle({
  todayPnl,
  dailyPnl,
  open,
  onToggle,
}: {
  todayPnl: number
  dailyPnl: ReadonlyMap<string, { pnl: number; count: number }>
  open: boolean
  onToggle: () => void
}) {
  const [month, setMonth] = useState(() => {
    const [year, monthNumber] = indiaDate(new Date()).split('-').map(Number)
    return new Date(Date.UTC(year, monthNumber - 1, 1))
  })
  const year = month.getUTCFullYear()
  const monthIndex = month.getUTCMonth()
  const today = indiaDate(new Date())
  const [todayYear, todayMonth] = today.split('-').map(Number)
  const isCurrentMonth = year === todayYear && monthIndex === todayMonth - 1
  const monthTitle = new Intl.DateTimeFormat('en-IN', {
    month: 'long', year: 'numeric', timeZone: 'UTC',
  }).format(month)
  const dayCount = new Date(Date.UTC(year, monthIndex + 1, 0)).getUTCDate()
  const offset = (new Date(Date.UTC(year, monthIndex, 1)).getUTCDay() + 6) % 7
  const cells: (number | null)[] = [
    ...Array.from({ length: offset }, () => null),
    ...Array.from({ length: dayCount }, (_, index) => index + 1),
  ]

  return <div className="pnl-calendar-anchor">
    <button
      className={`pnl-summary ${todayPnl > 0 ? 'positive' : todayPnl < 0 ? 'negative' : ''}`}
      type="button"
      aria-label={`Today's realized paper P&L ${money(todayPnl, 0)}. Open P&L calendar`}
      aria-expanded={open}
      aria-controls="pnl-calendar"
      onClick={onToggle}
    >
      <CalendarDays size={15}/>
      <span><small>TODAY P&amp;L</small><b>{money(todayPnl, 0)}</b></span>
    </button>
    {open && <div className="pnl-calendar-popover" id="pnl-calendar" role="dialog" aria-label="Daily realized paper P&L calendar">
      <div className="pnl-calendar-heading">
        <button type="button" aria-label="Previous month" onClick={() => setMonth(value => new Date(Date.UTC(value.getUTCFullYear(), value.getUTCMonth() - 1, 1)))}>
          <ArrowLeft size={15}/>
        </button>
        <b>{monthTitle}</b>
        <button
          type="button"
          aria-label="Next month"
          disabled={isCurrentMonth}
          onClick={() => setMonth(value => new Date(Date.UTC(value.getUTCFullYear(), value.getUTCMonth() + 1, 1)))}
        >
          <ArrowRight size={15}/>
        </button>
      </div>
      <div className="pnl-calendar-grid">
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(day =>
          <span className="pnl-calendar-weekday" key={day}>{day}</span>,
        )}
        {cells.map((day, index) => {
          if (day == null) return <span className="pnl-calendar-empty" key={`empty-${index}`}/>
          const key = `${year}-${String(monthIndex + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`
          const total = dailyPnl.get(key)
          const resultTone = total ? (total.pnl > 0 ? 'positive' : total.pnl < 0 ? 'negative' : 'flat') : ''
          return <div
            className={`pnl-calendar-day ${resultTone} ${key === today ? 'today' : ''}`}
            key={key}
            title={total ? `${total.count} closed paper trade${total.count === 1 ? '' : 's'}` : undefined}
          >
            <span>{day}</span>
            {total ? <b>{money(total.pnl, 0)}</b> : <small>—</small>}
          </div>
        })}
      </div>
      <div className="pnl-calendar-footer">
        <span>Realized P&amp;L · India time (IST)</span>
        <span>Open trades are not included</span>
      </div>
    </div>}
  </div>
}

function JournalPage({ trades, onClose }: { trades: PaperTrade[]; onClose: (trade: PaperTrade) => void }) {
  const [period, setPeriod] = useState<'today' | 'all'>('today')
  const today = indiaDate(new Date())
  const visibleTrades = period === 'today'
    ? trades.filter(trade => indiaDate(new Date(trade.created_at)) === today)
    : trades
  const closedTrades = visibleTrades.filter(trade => trade.status !== 'open' && trade.pnl != null)
  const pnlValues = closedTrades.flatMap(trade => trade.pnl == null ? [] : [trade.pnl])
  const wins = pnlValues.filter(value => value > 0)
  const losses = pnlValues.filter(value => value < 0)
  const grossProfit = wins.reduce((total, value) => total + value, 0)
  const grossLoss = Math.abs(losses.reduce((total, value) => total + value, 0))
  const netPnl = pnlValues.reduce((total, value) => total + value, 0)
  const winRate = pnlValues.length ? wins.length / pnlValues.length : null
  const profitFactor = grossLoss ? grossProfit / grossLoss : null

  return <>
    <div className="page-subheader">
      <div>
        <div className="eyebrow"><span className="eyebrow-dot"/> PERSONAL PERFORMANCE</div>
        <h1>Paper journal <span className="paper-pill"><ShieldCheck size={12}/> PAPER MODE</span></h1>
        <p className="welcome-sub">A transparent record of your decisions. Separate from model outcomes.</p>
      </div>
    </div>
    <div className="journal-period-row">
      <div className="journal-period-switch" role="group" aria-label="Filter journal by date">
        <button type="button" aria-pressed={period === 'today'} className={period === 'today' ? 'active' : ''} onClick={() => setPeriod('today')}>Today</button>
        <button type="button" aria-pressed={period === 'all'} className={period === 'all' ? 'active' : ''} onClick={() => setPeriod('all')}>All time</button>
      </div>
      <span>{period === 'today' ? 'Current day · India time (IST)' : 'All recorded paper trades'}</span>
    </div>
    <div className="performance-cards">
      <Metric label="PAPER TRADES" value={String(visibleTrades.length)} icon={<BookOpen size={16}/>} />
      <Metric label="WIN RATE" value={winRate == null ? '—' : `${(winRate * 100).toFixed(1)}%`} icon={<TrendingUp size={16}/>} />
      <Metric label="NET P&L" value={money(netPnl, 0)} icon={<Activity size={16}/>} />
      <Metric label="PROFIT FACTOR" value={profitFactor == null ? '—' : profitFactor.toFixed(2)} icon={<FileChartColumnIncreasing size={16}/>} />
    </div>
    <div className="panel journal-table-panel">
      <div className="panel-heading">
        <div><h3>Trade history</h3><p>{visibleTrades.length} {period === 'today' ? 'trades for today' : 'recorded paper decisions'}</p></div>
        <span className="journal-mode"><ShieldCheck size={13}/> Paper trading only</span>
      </div>
      {visibleTrades.length ? <div className="trade-table">
        <div className="trade-table-head"><span>STOCK / DATE</span><span>DIRECTION</span><span>ENTRY / EXIT</span><span>QUANTITY</span><span>STATUS</span><span>NET P&L</span><span/></div>
        {visibleTrades.map(trade => <div className="trade-table-row" key={trade.id}>
          <div><b>{trade.symbol.replace('.NS', '')}</b><span>{trade.is_automatic ? 'AUTO PAPER · ' : ''}{new Date(trade.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}</span></div>
          <span className={`row-signal ${trade.direction.toLowerCase()}`}>{trade.direction}</span>
          <span>{money(trade.entry)} / {money(trade.exit_price)}</span>
          <span>{trade.quantity}</span>
          <span className={`trade-status ${trade.status}`}>{trade.status}{trade.trailing_active ? <small>TRAILING · STOP {money(trade.stop_loss)} · T3 {money(trade.target)}</small> : trade.target_one != null ? <small>TRAILS AT T1 · {money(trade.target_one)} · T3 {money(trade.target)}</small> : null}</span>
          <div className="trade-pnl-cell">
            <b className={trade.pnl == null ? '' : trade.pnl >= 0 ? 'positive' : 'negative'}>{money(trade.pnl, 2)}</b>
            {trade.pnl != null && <small>Gross {money(trade.gross_pnl, 2)} · fees {money(trade.estimated_charges, 2)}</small>}
          </div>
          {trade.status === 'open' && <button className="close-trade" onClick={() => onClose(trade)}>Close trade</button>}
        </div>)}
      </div> : <div className="journal-blank">
        <BookOpen size={23}/>
        <b>{period === 'today' ? 'No paper trades today' : 'Your journal starts with your first paper trade'}</b>
        <span>{period === 'today' ? 'Choose All time to see earlier trades.' : 'Accept an enabled setup or enable automatic paper mode in Settings.'}</span>
      </div>}
    </div>
    <div className="disclaimer"><ShieldCheck size={14}/><span>Net P&amp;L deducts estimated Groww NSE intraday charges. Paper fills remain simulated; actual brokerage, taxes, slippage, order fills, and market impact may differ.</span></div>
  </>
}

function Metric({ label, value, icon }: { label: string; value: string; icon: ReactNode }) {
  return <div className="metric-card"><div className="metric-label">{label}<span>{icon}</span></div><b>{value}</b><small>Paper performance only</small></div>
}

function EvaluationPage({ evaluation, review, reviewError, opportunities }: {
  evaluation: PaperEvaluation | null
  review: StrategyReview | null
  reviewError: string
  opportunities: Opportunity[]
}) {
  const dates = evaluation?.date_span
  const metric = (title: string, description: string, data: PaperEvaluationMetric) => (
    <section className="evaluation-card" key={title}>
      <div className="evaluation-card-heading"><h3>{title}</h3><span>{data.observations} observed</span></div>
      <p>{description}</p>
      <div className="evaluation-primary"><b>{data.win_rate == null ? '—' : `${(data.win_rate * 100).toFixed(1)}%`}</b><span>target reached first<br/>of resolved outcomes</span></div>
      <dl>
        <div><dt>Target first</dt><dd>{data.wins}</dd></div>
        <div><dt>Stop first</dt><dd>{data.losses}</dd></div>
        <div><dt>Timed out</dt><dd>{data.timeouts}</dd></div>
        <div><dt>Awaiting data</dt><dd>{data.unknown}</dd></div>
        <div><dt>Target rate, excluding timeouts</dt><dd>{data.decisive_win_rate == null ? '—' : `${(data.decisive_win_rate * 100).toFixed(1)}%`}</dd></div>
        <div><dt>Average result</dt><dd>{data.expectancy_r == null ? '—' : `${data.expectancy_r.toFixed(2)}R`}</dd></div>
      </dl>
      <small>{data.resolved_samples} of {data.observations} observations resolved with usable bars.</small>
    </section>
  )

  return <div className="evaluation-page">
    <div className="page-subheader"><div><div className="eyebrow"><span className="eyebrow-dot"/> RULE EVALUATION</div><h1>Model health</h1><p className="welcome-sub">See what happened after the fixed rules recorded a setup—not a prediction of what happens next.</p></div></div>
    <section className="evaluation-intro">
      <div><b>This is evidence, not machine learning</b><p>The app does not train itself or change its rules. It records directional observations during authenticated scans and evaluates them against later five-minute provider bars. Resolved BUY/SELL observations now feed the same-stock, same-direction 30-example eligibility check.</p></div>
      <div className="evaluation-meta"><span>Strategy <b>{evaluation?.strategy_version ?? '—'}</b></span><span>Observation window <b>up to 12 bars · same session</b></span><span>Period <b>{dates?.start ? new Date(dates.start).toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata' }) : 'No observations'} – {dates?.end ? new Date(dates.end).toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata' }) : '—'}</b></span></div>
    </section>
    <section className="evaluation-counts" aria-label="Observation counts">
      <div><span>ALL OBSERVATIONS</span><b>{evaluation?.total_observations ?? 0}</b></div>
      <div><span>BUY / SELL CALLS</span><b>{evaluation?.buy_sell_observations ?? 0}</b></div>
      <div><span>WAIT CHECKS</span><b>{evaluation?.wait_observations ?? 0}</b></div>
      <div><span>STILL PENDING</span><b>{evaluation?.pending_observations ?? 0}</b></div>
      <div><span>UNKNOWN / DATA GAP</span><b>{evaluation?.unknown_observations ?? 0}</b></div>
    </section>
    <section className="sample-progress">
      <div className="evaluation-section-title">
        <h2>30-example eligibility progress</h2>
        <p>Per stock and direction · only resolved BUY/SELL outcomes count</p>
      </div>
      {opportunities.length
        ? <div className="sample-progress-list">{opportunities.map(item => (
          <article className="sample-progress-row" key={item.symbol}>
            <b>{item.symbol.replace('.NS', '')}</b>
            {(['BUY', 'SELL'] as const).map(direction => {
              const count = item.historical_samples[direction] ?? 0
              const remaining = Math.max(0, 30 - count)
              return <div className="sample-progress-direction" key={direction}>
                <span>{direction}</span>
                <progress value={Math.min(count, 30)} max={30} aria-label={`${item.symbol} ${direction}: ${count} of 30 resolved examples`}/>
                <b>{Math.min(count, 30)}/30</b>
                <small>{remaining ? `${remaining} more` : 'sample met'}</small>
              </div>
            })}
          </article>
        ))}</div>
        : <div className="strategy-review-empty">Progress appears after a market scan. Keep the app signed in and open during market hours to record and resolve directional observations.</div>}
      <p className="sample-progress-note">Only completed outcomes from earlier scans count; WAIT diagnostics, pending outcomes, and unknown data do not. Counts refresh with the market scan and are private to your account. Reaching 30 is necessary, not a profit guarantee; the fee-aware expectancy filter still applies.</p>
    </section>
    <div className="evaluation-section-title"><h2>Outcome comparison</h2><p>BUY/SELL evaluates recorded calls. WAIT is hypothetical and never counts as a paper trade.</p></div>
    <div className="evaluation-grid">
      {metric('BUY / SELL calls', 'Did a recorded directional call reach its target before its stop?', evaluation?.directional ?? emptyEvaluationMetric)}
      {metric('WAIT · hypothetical BUY', 'If a BUY had been taken when the rules said WAIT, what followed?', evaluation?.wait_long ?? emptyEvaluationMetric)}
      {metric('WAIT · hypothetical SELL', 'If a SELL had been taken when the rules said WAIT, what followed?', evaluation?.wait_short ?? emptyEvaluationMetric)}
    </div>
    <StrategyReviewPanel review={review} error={reviewError}/>
    <section className="evaluation-explainer">
      <h2>How to read these numbers</h2>
      <div><p><b>Target-first rate</b> is target hits divided by all resolved outcomes, including timeouts. The separate rate excluding timeouts compares only cases where target or stop was reached.</p>
      <p><b>R (risk unit)</b> is the distance between the recorded entry and stop. For example, +1.5R means the hypothetical result was 1.5 times that initial risk; negative R means a loss.</p>
      <p><b>Timed out</b> means neither level was reached in the evaluation window; its result is measured at the window's last close. <b>Unknown</b> means provider data was incomplete, so it is not included in rates or expectancy.</p></div>
      <p className="evaluation-caution">Small samples can be misleading. These are per-account observations collected only while the signed-in app is active; they are not independent validation, live fills, or a guarantee of future performance. WAIT scenarios stay separate from journal P&amp;L and do not count toward directional setup eligibility.</p>
    </section>
  </div>
}

const emptyEvaluationMetric: PaperEvaluationMetric = {
  observations: 0, resolved_samples: 0, wins: 0, losses: 0, timeouts: 0, unknown: 0,
  win_rate: null, decisive_win_rate: null, expectancy_r: null,
}

function StrategyReviewPanel({ review, error }: { review: StrategyReview | null; error: string }) {
  return <section className="strategy-review">
    <div className="evaluation-section-title">
      <h2>Strategy improvement review</h2>
      <p>Evidence-led review only · active rules are never changed automatically</p>
    </div>
    {error ? <div className="strategy-review-empty">{error}</div> : !review
      ? <div className="strategy-review-empty">Loading your private strategy review…</div>
      : <>
        <div className="strategy-review-summary">
          <b>{review.status === 'exploratory' ? 'Exploratory evidence available' : 'Collecting evidence'}</b>
          <span>{review.summary}</span>
          <small>Current strategy: {review.strategy_version}</small>
        </div>
        <div className="strategy-review-columns">
          <article className="strategy-review-card">
            <h3>Model health · all directional calls</h3>
            <div className="strategy-review-stats">
              <span>Resolved <b>{review.signal_observations.resolved_directional}</b></span>
              <span>Target first <b>{review.signal_observations.win_rate == null ? '—' : `${(review.signal_observations.win_rate * 100).toFixed(1)}%`}</b></span>
              <span>Average result <b>{review.signal_observations.expectancy_r == null ? '—' : `${review.signal_observations.expectancy_r.toFixed(2)}R`}</b></span>
            </div>
            {review.signal_observations.indicator_patterns.length
              ? <div className="strategy-review-findings">{review.signal_observations.indicator_patterns.map(pattern =>
                <div key={pattern.indicator}>
                  <b>{pattern.indicator}</b>
                  <span>Below/equal {pattern.split_value}: {(pattern.lower_win_rate * 100).toFixed(1)}% ({pattern.lower_samples}); above: {(pattern.higher_win_rate * 100).toFixed(1)}% ({pattern.higher_samples})</span>
                  <small>{pattern.observation} {pattern.caution}</small>
                </div>,
              )}</div>
              : <p className="strategy-review-note">No indicator pattern meets the minimum sample and difference checks. At least {review.minimum_directional_samples} resolved directional outcomes are needed before comparisons.</p>}
          </article>
          <article className="strategy-review-card">
            <h3>Paper journal · selected simulated trades</h3>
            <div className="strategy-review-stats">
              <span>Closed <b>{review.paper_journal.closed_trades}</b></span>
              <span>Win rate <b>{review.paper_journal.win_rate == null ? '—' : `${(review.paper_journal.win_rate * 100).toFixed(1)}%`}</b></span>
              <span>Net P&amp;L <b>{money(review.paper_journal.net_pnl, 0)}</b></span>
            </div>
            {review.paper_journal.weak_spots.length
              ? <div className="strategy-review-findings">{review.paper_journal.weak_spots.map(spot =>
                <div key={`${spot.symbol}-${spot.direction}`}>
                  <b>{spot.symbol.replace('.NS', '')} · {spot.direction}</b>
                  <span>{spot.closed_trades} closed · {(spot.win_rate * 100).toFixed(1)}% wins · {money(spot.net_pnl, 0)} net</span>
                  <small>Review this subgroup; fewer than five trades are not flagged.</small>
                </div>,
              )}</div>
              : <p className="strategy-review-note">No symbol/direction subgroup with at least five closed trades has negative net P&amp;L.</p>}
          </article>
        </div>
        <p className="strategy-review-guardrail">{review.guardrails.join(' ')}</p>
      </>}
  </section>
}

function SettingsPage({ settings, onSave }: {
  settings: RiskSettings | null
  onSave: (value: Pick<RiskSettings, 'paper_capital_inr' | 'paper_risk_percent' | 'daily_allocation_inr' | 'auto_paper_enabled'>) => Promise<void>
}) {
  const [capital, setCapital] = useState(settings?.paper_capital_inr ?? 100_000)
  const [risk, setRisk] = useState(settings?.paper_risk_percent ?? 0.5)
  const [allocation, setAllocation] = useState(settings?.daily_allocation_inr ?? settings?.paper_capital_inr ?? 100_000)
  const [autoPaperEnabled, setAutoPaperEnabled] = useState(settings?.auto_paper_enabled ?? false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!settings) return
    setCapital(settings.paper_capital_inr)
    setRisk(settings.paper_risk_percent)
    setAllocation(settings.daily_allocation_inr)
    setAutoPaperEnabled(settings.auto_paper_enabled)
  }, [settings])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try { await onSave({ paper_capital_inr: capital, paper_risk_percent: risk, daily_allocation_inr: allocation, auto_paper_enabled: autoPaperEnabled }) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Settings could not be saved.') }
    finally { setBusy(false) }
  }

  return <><div className="page-subheader"><div><div className="eyebrow"><span className="eyebrow-dot"/> PERSONAL WORKSPACE</div><h1>Risk settings</h1><p className="welcome-sub">These paper-trading defaults are private to your signed-in account.</p></div></div><form className="panel settings-form" onSubmit={event => void submit(event)}><div className="panel-heading"><div><h3>Paper risk limits</h3><p>Used to size paper setups; not connected to a broker.</p></div><span className="journal-mode"><ShieldCheck size={13}/> Private to your account</span></div><label>REFERENCE PAPER CAPITAL (₹)<input type="number" min="0.01" step="any" required value={capital} onChange={event => setCapital(Number(event.target.value))}/><small>Any positive amount. Used as a reference to calculate per-trade risk; this is not actual investment funds.</small></label><label>MAXIMUM RISK PER TRADE (%)<input type="number" min="0.01" step="any" required value={risk} onChange={event => setRisk(Number(event.target.value))}/><small>Any positive percentage is allowed. Values above 100% set a paper risk budget larger than your reference capital.</small></label><label>DAILY PAPER ALLOCATION (₹)<input type="number" min="0.01" step="any" required value={allocation} onChange={event => setAllocation(Number(event.target.value))}/><small>Any positive paper-only notional budget, initially equal to reference paper capital. Open paper positions reserve notional until closed.</small></label><label className="settings-auto"><input type="checkbox" checked={autoPaperEnabled} onChange={event => setAutoPaperEnabled(event.target.checked)}/><span><b>Enable automatic paper trading</b><small>Automatically record eligible BUY/SELL setups in your paper journal. Scans run every 60 seconds only while you are signed in with the app open. No broker orders are sent.{autoPaperEnabled && settings?.auto_paper_start_date ? ` Automatic entries start on ${new Date(`${settings.auto_paper_start_date}T00:00:00+05:30`).toLocaleDateString('en-IN', {day: '2-digit', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata'})}.` : ''} Past days are never backfilled.</small></span></label><div className="settings-risk-preview"><ShieldCheck size={15}/><span>Daily allocation · used · remaining</span><b>{money(allocation, 0)} · {money(settings?.daily_allocation_used_inr, 0)} · {money(Math.max(0, allocation - (settings?.daily_allocation_used_inr ?? 0)), 0)}</b></div>{error && <div className="backtest-error" role="alert">{error}</div>}<button className="paper-accept settings-save" disabled={busy}>{busy ? 'Saving…' : 'Save personal settings'}</button></form><div className="coming-note settings-privacy"><ShieldCheck size={16}/><span>Your trades, observations, and risk settings are stored in Supabase and scoped by database row-level security to your account. Use a strong, unique password and enable email confirmation in Supabase Auth.</span></div></>
}

function BacktestPage({ symbols, initialCapital, initialRisk }: { symbols: string[]; initialCapital: number; initialRisk: number }) {
  const [symbol, setSymbol] = useState(symbols[0] ?? 'RELIANCE.NS')
  const [start, setStart] = useState(() => indiaDate(new Date(Date.now() - 30 * 86_400_000)))
  const [end, setEnd] = useState(() => indiaDate(new Date()))
  const [capital, setCapital] = useState(initialCapital)
  const [risk, setRisk] = useState(initialRisk)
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

  return <><div className="page-subheader"><div><div className="eyebrow"><span className="eyebrow-dot"/> HISTORICAL SIMULATION</div><h1>Strategy backtest</h1><p className="welcome-sub">Test the fixed rules against past data before interpreting current paper observations.</p></div></div><section className="backtest-guide"><b>What this test does</b><span>For one stock and date range, it finds fixed EMA/VWAP setups on 15-minute bars, enters at the next bar open, places an ATR-based stop and a 1.5R target, and exits at a touched level or the session's remaining test window. It estimates brokerage and slippage; it does not place orders.</span></section><div className="backtest-layout"><form className="panel backtest-form" onSubmit={event => void submit(event)}><div className="panel-heading"><div><h3>Test parameters</h3><p>Historical provider data is limited to approximately 60 days.</p></div></div><label>STOCK<select value={symbol} onChange={event => setSymbol(event.target.value)}>{(symbols.length ? symbols : ['RELIANCE.NS']).map(item => <option key={item} value={item}>{item.replace('.NS', '')}</option>)}</select></label><div className="form-two"><label>START DATE<input required type="date" value={start} max={end} onChange={event => setStart(event.target.value)}/></label><label>END DATE<input required type="date" value={end} min={start} max={indiaDate(new Date())} onChange={event => setEnd(event.target.value)}/></label></div><div className="form-two"><label>INITIAL CAPITAL (₹)<input type="number" min="1000" step="1000" value={capital} onChange={event => setCapital(Number(event.target.value))}/></label><label>RISK PER TRADE (%)<input type="number" min=".1" max="5" step=".1" value={risk} onChange={event => setRisk(Number(event.target.value))}/></label></div><div className="form-two"><label>BROKERAGE ESTIMATE (%)<input type="number" min="0" max="1" step=".01" value={brokerage} onChange={event => setBrokerage(Number(event.target.value))}/></label><label>SLIPPAGE ESTIMATE (%)<input type="number" min="0" max="1" step=".01" value={slippage} onChange={event => setSlippage(Number(event.target.value))}/></label></div><button className="paper-accept backtest-submit" disabled={loading}>{loading ? <><RefreshCw size={14} className="spin"/> Running simulation…</> : <><Activity size={14}/> Run backtest</>}</button>{error && <div className="backtest-error">{error}</div>}<div className="backtest-warning"><ShieldCheck size={15}/><span>Fixed, unoptimized rules. Results use historical provider bars and exclude taxes. No future information is used to form entry features.</span></div></form><div className="panel backtest-results">{result ? <><div className="panel-heading"><div><h3>{result.symbol.replace('.NS', '')} · {result.timeframe} results</h3><p>{new Date(result.date_range.start).toLocaleDateString('en-IN')} — {new Date(result.date_range.end).toLocaleDateString('en-IN')} · data source may be delayed</p></div><span className="journal-mode"><ShieldCheck size={13}/> Simulation</span></div><div className="performance-cards backtest-metrics"><Metric label="TOTAL TRADES" value={String(result.trades)} icon={<BookOpen size={15}/>} /><Metric label="WIN RATE" value={result.win_rate == null ? '—' : `${(result.win_rate * 100).toFixed(1)}%`} icon={<TrendingUp size={15}/>} /><Metric label="TOTAL RETURN" value={percent(result.total_return * 100)} icon={<Activity size={15}/>} /><Metric label="MAX DRAWDOWN" value={`${(result.max_drawdown * 100).toFixed(1)}%`} icon={<TrendingDown size={15}/>} /></div><EquityCurve values={result.equity_curve}/><div className="backtest-stat-grid"><span>Profit factor <b>{result.profit_factor?.toFixed(2) ?? '—'}</b></span><span>Expectancy <b>{money(result.expectancy, 0)}</b></span><span>Average win <b>{money(result.average_profit, 0)}</b></span><span>Average loss <b>{money(result.average_loss, 0)}</b></span><span>Per-trade Sharpe <b>{result.sharpe?.toFixed(2) ?? '—'}</b></span><span>Final equity <b>{money(result.final_equity, 0)}</b></span></div><p className="validation-note">{result.validation_note}</p></> : <div className="journal-blank"><FileChartColumnIncreasing size={25}/><b>Backtest results appear here</b><span>Choose a liquid symbol and date range, then run the fixed-rule simulation.</span></div>}</div></div><div className="disclaimer"><ShieldCheck size={14}/><span>Backtest ≠ live performance. Past results are not predictive. Provider history, costs, and bar-based fills are approximations.</span></div></>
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
  if (tab === 'Model health') {
    return <div className="coming-soon model-health-page"><div className="coming-icon"><Activity size={24}/></div><div className="eyebrow"><span className="eyebrow-dot"/> SIGNAL TRANSPARENCY</div><h1>Model health</h1><p>This MVP does not train or deploy a machine-learning model. Live BUY/SELL candidates come from fixed EMA, VWAP, RSI, and multi-timeframe rules.</p><div className="model-health-grid"><section><b>What produces a direction?</b><span>BUY/SELL requires fresh completed five-minute bars, regular NSE market hours, aligned EMA20/EMA50 and VWAP, RSI confirmation, and matching 15-minute trend.</span></section><section><b>What does the percentage mean?</b><span>It is the raw target-before-stop frequency for prior matching setups—not model confidence or calibrated accuracy. It is withheld until at least 30 resolved examples exist.</span></section><section><b>When is a signal tradable in paper mode?</b><span>Only when the sample threshold, positive conservative expectancy after estimated charges, data-quality checks, and configured risk-based position sizing all pass. Otherwise the setup remains WAIT.</span></section><section><b>How should accuracy be validated?</b><span>Use out-of-sample, walk-forward results with realistic costs and enough trades. The current fixed-rule backtest is not an ML training or validation report.</span></section></div><div className="coming-note"><ShieldCheck size={16}/><span>No accuracy claim is made until a model is trained, calibrated, and evaluated on unseen data.</span></div></div>
  }
  return <div className="coming-soon"><div className="coming-icon"><SlidersHorizontal size={24}/></div><div className="eyebrow"><span className="eyebrow-dot"/> MVP ROADMAP</div><h1>{tab}</h1><p>No trained or calibrated machine-learning model is shipped in this MVP. Probabilities are withheld until enough historical analogues are available.</p><div className="roadmap-tag"><Clock3 size={14}/> Not yet implemented</div><div className="coming-note"><ShieldCheck size={16}/><span>Nothing is simulated or presented as completed performance. This section will become available when its data and validation requirements are met.</span></div><a href="/api/docs" target="_blank" rel="noreferrer">Explore the API documentation <ExternalLink size={14}/></a></div>
}

export default App
