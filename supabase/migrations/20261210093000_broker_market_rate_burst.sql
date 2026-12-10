-- Property cross-search limits: keep the hourly ceiling as the hard stop and add
-- a per-minute window so one normal brief (many keywords with paging) is not
-- throttled mid-search. Search and option reads: 600 per hour per workspace with
-- a 60-per-minute burst. Contact reveals stay at 10 per hour.
--
-- A refusal is a limit, not an outage: routers/broker_market.py turns a false
-- return into 429 with Retry-After and the minutes to wait.
create or replace function public.broker_market_take_rate(p_reader text,p_operation text)
returns boolean language plpgsql security definer set search_path=public,pg_temp set statement_timeout='2s'
as $$
declare used integer; used_minute integer; cap integer; cap_minute integer;
begin
 if p_reader='' or p_operation not in ('search','get','contact') then return false; end if;
 cap := case when p_operation='contact' then 10 else 600 end;
 cap_minute := case when p_operation='contact' then 10 else 60 end;
 insert into public.broker_market_rate_windows values(p_reader,p_operation||':minute',date_trunc('minute',now()),1)
 on conflict(reader,operation,window_start) do update set uses=broker_market_rate_windows.uses+1
 returning uses into used_minute;
 insert into public.broker_market_rate_windows values(p_reader,p_operation,date_trunc('hour',now()),1)
 on conflict(reader,operation,window_start) do update set uses=broker_market_rate_windows.uses+1
 returning uses into used;
 -- Fixed-size expiry cleanup is independent of source history.
 delete from public.broker_market_rate_windows where window_start < now()-interval '2 days';
 return used <= cap and used_minute <= cap_minute;
end $$;
revoke all on function public.broker_market_take_rate(text,text) from public,anon,authenticated;
grant execute on function public.broker_market_take_rate(text,text) to service_role;
