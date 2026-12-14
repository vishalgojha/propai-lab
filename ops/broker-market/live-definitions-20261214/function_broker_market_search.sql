-- Captured from production 2026-12-14 11:17 IST via pg_get_functiondef(...).
-- This is the exact live definition, including SET statement_timeout TO '12s'.
-- Reverting to it is running this file as-is.

CREATE OR REPLACE FUNCTION public.broker_market_search(
  p_terms jsonb,
  p_property_pattern text,
  p_since timestamp with time zone,
  p_until timestamp with time zone,
  p_limit integer DEFAULT 11,
  p_last_id bigint DEFAULT NULL::bigint,
  p_last_at timestamp with time zone DEFAULT NULL::timestamp with time zone
) RETURNS TABLE(raw_id bigint, body text, posted_at timestamp with time zone, sender_phone text, sender_jid text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path TO 'public', 'pg_temp'
SET statement_timeout TO '12s'
AS $function$
 select r.raw_id, r.body, r.posted_at,r.sender_phone,r.sender_jid from public.broker_market_eligible_source_rows r
 where p_limit between 1 and 21
   and p_since >= p_until - interval '90 days' and p_until >= p_since
   and jsonb_typeof(p_terms) = 'array' and jsonb_array_length(p_terms) between 1 and 5
   and r.posted_at >= p_since and r.posted_at <= p_until
   and (p_last_id is null or (r.posted_at,r.raw_id) < (p_last_at,p_last_id))
   and to_tsvector('english',r.body) @@ websearch_to_tsquery('english',
     (select string_agg('"' || replace(term,'"','') || '"',' OR ')
      from jsonb_array_elements(p_terms) term_group, jsonb_array_elements_text(term_group) term))
   and r.body ~* p_property_pattern
   and not exists (
     select 1 from jsonb_array_elements(p_terms) term_group
     where not exists (
       select 1 from jsonb_array_elements_text(term_group) term
       where length(term) between 2 and 100
         and r.body ilike '%' || replace(replace(replace(term,'\','\\'),'%','\%'),'_','\_') || '%' escape '\'
     )
   )
 order by r.posted_at desc,r.raw_id desc limit least(greatest(p_limit,1),21)
$function$;
