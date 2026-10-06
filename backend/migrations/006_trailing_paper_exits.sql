alter table public.paper_trades
    add column if not exists target_one numeric,
    add column if not exists trailing_active boolean not null default false,
    add column if not exists trail_extreme numeric,
    add column if not exists last_exit_bar_at timestamptz;

alter table public.paper_trades
    drop constraint if exists paper_trade_levels_match_direction;

alter table public.paper_trades
    add constraint paper_trade_levels_match_direction check (
        (
            direction = 'BUY'
            and target > entry
            and (target_one is null or (target_one > entry and target_one < target))
        )
        or (
            direction = 'SELL'
            and target < entry
            and (target_one is null or (target_one < entry and target_one > target))
        )
    ),
    add constraint paper_trade_trailing_state_consistent check (
        (trailing_active and target_one is not null and trail_extreme is not null)
        or (not trailing_active and trail_extreme is null)
    );

create or replace function public.prevent_paper_trailing_stop_regression()
returns trigger
language plpgsql
set search_path = public
as $$
begin
    if old.status = 'open' and new.status = 'open' and old.trailing_active then
        if not new.trailing_active then
            raise exception 'An active paper trailing stop cannot be disabled'
                using errcode = '23514';
        elsif old.direction = 'BUY'
            and (new.stop_loss < old.stop_loss or new.trail_extreme < old.trail_extreme) then
            raise exception 'A paper trailing stop cannot move backward'
                using errcode = '23514';
        elsif old.direction = 'SELL'
            and (new.stop_loss > old.stop_loss or new.trail_extreme > old.trail_extreme) then
            raise exception 'A paper trailing stop cannot move backward'
                using errcode = '23514';
        end if;
    end if;
    if old.status = 'open' and new.status = 'open'
        and old.last_exit_bar_at is not null
        and (new.last_exit_bar_at is null or new.last_exit_bar_at < old.last_exit_bar_at) then
        raise exception 'The last processed paper bar cannot move backward'
            using errcode = '23514';
    end if;
    return new;
end;
$$;

drop trigger if exists paper_trade_trailing_stop_regression on public.paper_trades;
create trigger paper_trade_trailing_stop_regression
    before update on public.paper_trades
    for each row execute function public.prevent_paper_trailing_stop_regression();
