alter table public.user_settings
    add column if not exists auto_paper_start_date date;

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
    configured_auto_start date;
    open_notional numeric;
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

    select paper_capital_inr, paper_risk_percent, daily_allocation_inr,
           auto_paper_enabled, auto_paper_start_date
    into configured_capital, configured_risk_percent, configured_daily_allocation,
         configured_auto_paper, configured_auto_start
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

    if new.is_automatic then
        if not configured_auto_paper then
            raise exception 'Automatic paper trading is not enabled in personal settings'
                using errcode = '23514';
        end if;
        if configured_auto_start is null or configured_auto_start > india_now::date then
            raise exception 'Automatic paper trading has not started; past days are never backfilled'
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
