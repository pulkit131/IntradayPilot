alter table public.user_settings
    drop constraint if exists user_settings_paper_capital_inr_check,
    drop constraint if exists user_settings_paper_risk_percent_check,
    drop constraint if exists user_settings_daily_allocation_inr_check;

alter table public.user_settings
    add constraint user_settings_paper_capital_inr_check
        check (paper_capital_inr > 0),
    add constraint user_settings_paper_risk_percent_check
        check (paper_risk_percent > 0),
    add constraint user_settings_daily_allocation_inr_check
        check (daily_allocation_inr > 0);
