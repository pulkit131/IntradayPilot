alter table public.paper_trades
    add column if not exists gross_pnl numeric,
    add column if not exists estimated_charges numeric not null default 0;

with closed_trades as (
    select
        id,
        pnl as previous_pnl,
        case when direction = 'BUY' then entry * quantity else exit_price * quantity end as buy_turnover,
        case when direction = 'BUY' then exit_price * quantity else entry * quantity end as sell_turnover,
        entry * quantity as entry_turnover,
        exit_price * quantity as exit_turnover
    from public.paper_trades
    where status <> 'open'
        and pnl is not null
        and exit_price is not null
),
calculated as (
    select
        id,
        previous_pnl,
        round((
            greatest(5::numeric, least(20::numeric, entry_turnover * 0.001))
            + greatest(5::numeric, least(20::numeric, exit_turnover * 0.001))
            + sell_turnover * 0.00025
            + (buy_turnover + sell_turnover) * 0.0000297
            + (buy_turnover + sell_turnover) * 0.000001
            + (buy_turnover + sell_turnover) * 0.000001
            + buy_turnover * 0.00003
            + (
                greatest(5::numeric, least(20::numeric, entry_turnover * 0.001))
                + greatest(5::numeric, least(20::numeric, exit_turnover * 0.001))
                + (buy_turnover + sell_turnover) * 0.0000297
                + (buy_turnover + sell_turnover) * 0.000001
                + (buy_turnover + sell_turnover) * 0.000001
            ) * 0.18
        ), 2) as charges
    from closed_trades
)
update public.paper_trades as trade
set gross_pnl = calculated.previous_pnl,
    estimated_charges = calculated.charges,
    pnl = round(calculated.previous_pnl - calculated.charges, 2)
from calculated
where trade.id = calculated.id;

create or replace function public.enforce_paper_trade_budgets()
returns trigger
language plpgsql
security invoker
set search_path = public
as $$
declare
    configured_capital numeric;
    configured_risk_percent numeric;
    configured_daily_allocation numeric;
    configured_auto_paper boolean;
    open_notional numeric;
    buy_turnover numeric;
    sell_turnover numeric;
    brokerage numeric;
    estimated_charges numeric;
    transaction_charges numeric;
    india_now timestamp;
begin
    if new.user_id is distinct from auth.uid() then
        raise exception 'Paper trades must belong to the authenticated user'
            using errcode = '42501';
    end if;

    india_now := now() at time zone 'Asia/Kolkata';
    if extract(isodow from india_now) > 5
        or india_now::time < time '09:30'
        or india_now::time >= time '15:15' then
        raise exception 'New paper trades are allowed only on weekdays from 09:30 to 15:15 IST'
            using errcode = '23514';
    end if;

    select paper_capital_inr, paper_risk_percent, daily_allocation_inr, auto_paper_enabled
    into configured_capital, configured_risk_percent, configured_daily_allocation, configured_auto_paper
    from public.user_settings
    where user_id = auth.uid()
    for update;

    if not found then
        raise exception 'Personal paper risk settings are required'
            using errcode = '23514';
    end if;

    if exists (
        select 1
        from public.paper_trades
        where user_id = auth.uid()
            and status = 'open'
    ) then
        raise exception 'Only one open paper position is allowed per account'
            using errcode = '23514';
    end if;

    if new.is_automatic and not configured_auto_paper then
        raise exception 'Automatic paper trading is not enabled in personal settings'
            using errcode = '23514';
    end if;

    buy_turnover := new.quantity * case
        when new.direction = 'BUY' then new.entry else new.stop_loss end;
    sell_turnover := new.quantity * case
        when new.direction = 'BUY' then new.stop_loss else new.entry end;
    brokerage :=
        greatest(5::numeric, least(20::numeric, new.entry * new.quantity * 0.001))
        + greatest(5::numeric, least(20::numeric, new.stop_loss * new.quantity * 0.001));
    transaction_charges := (buy_turnover + sell_turnover) * (0.0000297 + 0.000001 + 0.000001);
    estimated_charges := round(brokerage
        + sell_turnover * 0.00025
        + (buy_turnover + sell_turnover) * 0.0000297
        + (buy_turnover + sell_turnover) * 0.000001
        + (buy_turnover + sell_turnover) * 0.000001
        + buy_turnover * 0.00003
        + (brokerage + transaction_charges) * 0.18, 2);

    if abs(new.entry - new.stop_loss) * new.quantity + estimated_charges
        > configured_capital * configured_risk_percent / 100 then
        raise exception 'Paper trade, including estimated Groww charges at the stop, exceeds the configured per-trade risk limit'
            using errcode = '23514';
    end if;

    select coalesce(sum(entry * quantity), 0)
    into open_notional
    from public.paper_trades
    where user_id = auth.uid() and status = 'open';

    if open_notional + new.entry * new.quantity > configured_daily_allocation then
        raise exception 'Paper trade exceeds the available daily allocation'
            using errcode = '23514';
    end if;
    return new;
end;
$$;
