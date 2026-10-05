alter table public.user_settings
    add column if not exists auto_paper_enabled boolean not null default false;

alter table public.paper_trades
    add column if not exists is_automatic boolean not null default false,
    add column if not exists signal_bar_time timestamptz,
    add column if not exists strategy_version text;

alter table public.paper_trades
    drop constraint if exists paper_trade_automatic_metadata_check;
alter table public.paper_trades
    add constraint paper_trade_automatic_metadata_check
    check (
        not is_automatic
        or (signal_bar_time is not null and strategy_version is not null
            and char_length(strategy_version) between 1 and 40)
    );

alter table public.paper_trades
    drop constraint if exists paper_trade_signal_idempotency;
alter table public.paper_trades
    add constraint paper_trade_signal_idempotency
    unique (user_id, symbol, signal_bar_time, strategy_version);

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
begin
    if new.user_id is distinct from auth.uid() then
        raise exception 'Paper trades must belong to the authenticated user'
            using errcode = '42501';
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

    if new.is_automatic then
        if not configured_auto_paper then
            raise exception 'Automatic paper trading is not enabled in personal settings'
                using errcode = '23514';
        end if;
        if exists (
            select 1
            from public.paper_trades
            where user_id = auth.uid()
                and symbol = new.symbol
                and status = 'open'
        ) then
            raise exception 'An open paper trade already exists for this stock'
                using errcode = '23514';
        end if;
    end if;

    if abs(new.entry - new.stop_loss) * new.quantity
        > configured_capital * configured_risk_percent / 100 then
        raise exception 'Paper trade exceeds the configured per-trade risk limit'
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

drop trigger if exists paper_trade_budget_guard on public.paper_trades;
create trigger paper_trade_budget_guard
    before insert on public.paper_trades
    for each row execute function public.enforce_paper_trade_budgets();
