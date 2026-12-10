-- Property cross-search regularly needs 3 to 5 seconds on a normal query
-- (measured: 2.5s for one locality term, 3.4s for three). Both functions gave
-- up at 4 and 5 seconds, so a large share of real searches aborted and the API
-- reported every abort as 503 "source access temporarily unavailable".
-- Give the query room to finish instead of failing a valid search; the HTTP
-- client timeout is 30s, so nothing downstream is cut earlier than this.
alter function public.broker_market_search(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz)
  set statement_timeout = '12s';
alter function public.broker_market_search_with_contacts(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz)
  set statement_timeout = '12s';
