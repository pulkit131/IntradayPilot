from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DataStatus(BaseModel):
    source: str
    observed_at: datetime | None
    freshness_minutes: float | None
    quality: Literal["good", "stale", "unavailable", "insufficient"]
    message: str


class MarketIndex(BaseModel):
    name: str
    symbol: str
    price: float | None
    change_percent: float | None
    status: Literal["good", "stale", "unavailable", "insufficient"]


class Overview(BaseModel):
    indices: list[MarketIndex]
    bias: str
    bias_reason: str
    breadth: str
    data: DataStatus
    updated_at: datetime


class Signal(BaseModel):
    direction: Literal["BUY", "SELL", "WAIT"]
    enabled: bool
    reason: str
    entry_low: float | None = None
    entry_high: float | None = None
    stop_loss: float | None = None
    targets: list[float] = Field(default_factory=list)
    risk_reward: float | None = None
    probability: float | None = None
    sample_size: int = 0
    signal_strength: int | None = None
    quantity: int | None = None
    max_risk_inr: float | None = None
    expected_net_pnl_inr: float | None = None


class OrderFlowProxy(BaseModel):
    label: str
    pressure: str
    volume_imbalance: float
    relative_volume: float
    vwap_deviation_pct: float
    close_location: float
    is_proxy: bool = True


class Opportunity(BaseModel):
    symbol: str
    company: str
    price: float | None
    change_percent: float | None
    opportunity_score: int | None = None
    indicators: dict[str, float | None]
    timeframe_trend: dict[str, str]
    signal: Signal
    data: DataStatus
    historical_samples: dict[str, int] = Field(default_factory=lambda: {"BUY": 0, "SELL": 0})
    order_flow_proxy: OrderFlowProxy | None = None


class OpportunitiesResponse(BaseModel):
    opportunities: list[Opportunity]
    updated_at: datetime
    auto_paper_pause_reason: str | None = None
    auto_paper_status: str | None = None


class PaperTradeCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    direction: Literal["BUY", "SELL"]
    entry: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    target: float = Field(gt=0)
    target_one: float | None = Field(default=None, gt=0)
    quantity: int = Field(gt=0)
    signal_reason: str = Field(min_length=1, max_length=500)


class PaperTradeUpdate(BaseModel):
    status: Literal["target", "stop", "manual", "invalidated"]
    exit_price: float = Field(gt=0)


class PaperTrade(BaseModel):
    id: int
    symbol: str
    direction: Literal["BUY", "SELL"]
    entry: float
    stop_loss: float
    target: float
    target_one: float | None = None
    trailing_active: bool = False
    trail_extreme: float | None = None
    last_exit_bar_at: datetime | None = None
    quantity: int
    signal_reason: str
    status: str
    exit_price: float | None
    pnl: float | None
    gross_pnl: float | None = None
    estimated_charges: float = 0
    is_automatic: bool = False
    created_at: datetime
    closed_at: datetime | None


class UserSettings(BaseModel):
    paper_capital_inr: float
    paper_risk_percent: float
    daily_allocation_inr: float
    auto_paper_enabled: bool = False
    auto_paper_start_date: str | None = None
    daily_allocation_used_inr: float = 0
    daily_allocation_remaining_inr: float = 0
    trading_day: str


class UserSettingsUpdate(BaseModel):
    paper_capital_inr: float = Field(gt=0, allow_inf_nan=False)
    paper_risk_percent: float = Field(gt=0, allow_inf_nan=False)
    daily_allocation_inr: float = Field(gt=0, allow_inf_nan=False)
    auto_paper_enabled: bool | None = None


class BacktestRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    start: datetime
    end: datetime
    initial_capital: float = Field(default=100_000, gt=0)
    risk_percent: float = Field(default=0.5, gt=0, le=5)
    brokerage_percent: float = Field(default=0.03, ge=0, le=1)
    slippage_percent: float = Field(default=0.02, ge=0, le=1)
