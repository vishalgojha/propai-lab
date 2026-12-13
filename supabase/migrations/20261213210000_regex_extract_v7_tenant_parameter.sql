CREATE OR REPLACE FUNCTION public.regex_extract_v7(p_tenant uuid, p_from bigint, p_to bigint, p_apply boolean DEFAULT false)
 RETURNS TABLE(raw_id bigint, seg_no integer, action text, card_type text, title text, price numeric, price_unit text, bhk text, area_sqft text, locality text, building text, why text, market_out_of_scope boolean)
 LANGUAGE plpgsql
AS $function$
declare
  m record; norm text; segs text[]; sg text; sub text; pseg text; cand text[];
  n_seg int; v_bhk text; v_intent text; v_card text; v_price numeric; v_unit text; v_praw text;
  v_area text; v_loc text; v_bldg text; v_title text; v_comm boolean; v_res boolean;
  v_sale boolean; v_rent boolean; v_out boolean; v_cr text; v_lakh text; v_k text; v_bare text;
  np int; nb int; c2 text[]; npm int; nbm int; cc text; ln text; acc text; np2 int; new_id bigint; v_why text; arr text[];
  junk text := 'amenit|parking|negotiab|option|configur|floor|lift|availab|urgent|spacious|facing|hindu|catholic|family|furnish|inventor|realty|listing|commercial|space|marine|bldg|wing|required|flats?$|multiple|premium|luxury|untouched|brand|new |view|only|deal|hot |rent|sale|nego|inclusive|carpet|ready|possession|tower$|^hill road|linking road|^road|^main';
begin
  for m in
    select rm.id, rm.message, rm.tenant_id, rm."timestamp" as msg_ts
    from raw_messages rm
    where rm.tenant_id = p_tenant
      and rm.is_group and rm.id between p_from and p_to
      and length(coalesce(rm.message,'')) > 40
      and not exists (select 1 from regex_listing_sources_v6 s where s.raw_message_id = rm.id)
  loop
    norm := normalize(m.message, NFKC);
    -- Devanagari and Arabic-Indic digits reach the numeric casts below
    -- as text; fold them to ASCII so a price or area written in Hindi
    -- digits cannot abort the whole pass.
    norm := translate(norm, '०१२३४५६७८९', '0123456789');
    norm := translate(norm, '٠١٢٣٤٥٦٧٨٩', '0123456789');
    norm := replace(norm, '*', ' ');
    norm := regexp_replace(norm, '(\d),(\d)', '\1\2', 'g');
    norm := regexp_replace(norm, '(\d),(\d)', '\1\2', 'g');
    norm := regexp_replace(norm, 'video\s+available', E'\u26a0', 'gi');
    norm := regexp_replace(norm, E'[\u2501\u2500_=~\\-\u2013\u2014]{4,}', E'\u26a0', 'g');
    norm := regexp_replace(norm, E'(^|\n)[ \t]*(\\d{1,2}[ \t]*[\\)\\]\\.][ \t]|[0-9]\ufe0f?\u20e3)', E'\\1\u26a0', 'g');
    segs := array(select trim(s) from regexp_split_to_table(norm, E'\u26a0') s where length(trim(s)) > 15);
    select count(distinct x[1]) into npm from (select regexp_matches(regexp_replace(norm, '(deposit|security|maintenance|brokerage|token|advance)[^\n]{0,30}', ' ', 'gi'), '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs|lacs?|lakhs?|lakh|lack|[kl])\y', 'gi') x) q;
    select count(distinct x[1]) into nbm from (select regexp_matches(norm, '(\d+(?:\.\d+)?)\s*[- ]?bhk', 'gi') x) q;
    if npm > 1 or nbm > 1 or array_length(segs,1) > 3 then segs := array[]::text[]; end if;
    n_seg := 0;
    foreach sg in array segs loop
      -- candidate units: whole segment, or if ambiguous, its blank-line blocks
      cand := array[sg];
      pseg := regexp_replace(sg, '(deposit|security|maintenance|brokerage|token|advance)[^\n]{0,30}', ' ', 'gi');
      select count(distinct x[1]) into np from (
        select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs)\y', 'gi') x
        union all select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*(?:lacs?|lakhs?|lakh|lack)\y', 'gi')
        union all select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*[kl]\y', 'gi')) q;
      select count(distinct x[1]) into nb from (select regexp_matches(sg, '(\d+(?:\.\d+)?)\s*[- ]?bhk', 'gi') x) q;
      if np > 1 or nb > 1 then
        cand := array(select trim(s) from regexp_split_to_table(sg, E'\n[ \t]*\n') s where length(trim(s)) > 15);
      end if;
      c2 := array[]::text[];
      foreach cc in array cand loop
        select count(distinct x[1]) into np2 from (
          select regexp_matches(regexp_replace(cc, '(deposit|security|maintenance|brokerage|token|advance)[^\n]{0,30}', ' ', 'gi'), '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs|lacs?|lakhs?|lakh|lack|[kl])\y', 'gi') x) q;
        if np2 > 1 and cc like E'%\n%' then
          acc := '';
          foreach ln in array string_to_array(cc, E'\n') loop
            if length(trim(ln)) = 0 then continue; end if;
            acc := acc || ' ' || ln;
            if ln ~* '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs|lacs?|lakhs?|lakh|lack|[kl])\y' and ln !~* 'deposit|security' then
              if length(trim(acc)) > 15 then c2 := c2 || trim(acc); end if;
              acc := '';
            end if;
          end loop;
          if length(trim(acc)) > 25 and acc ~* 'bhk|sq' then c2 := c2 || trim(acc); end if;
        else
          c2 := c2 || cc;
        end if;
      end loop;
      cand := c2;
      foreach sub in array cand loop
        n_seg := n_seg + 1;
        v_why := null;
        pseg := regexp_replace(sub, '(deposit|security|maintenance|brokerage|token|advance)[^\n]{0,30}', ' ', 'gi');
        select count(distinct x[1]) into np from (
          select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs)\y', 'gi') x
          union all select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*(?:lacs?|lakhs?|lakh|lack)\y', 'gi')
          union all select regexp_matches(pseg, '(\d+(?:\.\d+)?)\s*[kl]\y', 'gi')) q;
        select count(distinct x[1]) into nb from (select regexp_matches(sub, '(\d+(?:\.\d+)?)\s*[- ]?bhk', 'gi') x) q;
        v_bhk := (regexp_match(sub, '(\d+(?:\.\d+)?)\s*[- ]?bhk', 'i'))[1];
        if np > 1 then v_why := 'multi_price'; end if;
        if nb > 1 then v_why := 'multi_bhk'; end if;
        -- A post asking to rent or buy is demand, not inventory. The v6
        -- guard only caught 'required' and 'requirement', so a post
        -- beginning 'Require L & L' became a 12 lakh rental card.
        if sub ~* '\yrequire[sd]?\y|\yrequirement|\ywanted\y|\yneed(s|ed)?\y|\ylooking\s+for\y|\ybudget\y|\yclient\s+requirement|\yfor\s+an?\s+corporate' then v_why := 'requirement'; end if;
        if sub ~* '(\d(?:\.\d+)?)\s*(?:cr|crs|crore|lacs?|lakhs?|l)?\s*(?:-|–|to)\s*₹?\s*(\d(?:\.\d+)?)\s*(?:cr|crs|crore|lacs?|lakhs?)' then v_why := 'price_range'; end if;
        if sub ~* 'heavy\s+deposit|lakhs?\s*\+\s*\d{3,6}|\+\s*\d{4,6}\s*rent|deposit\s*[-:]?\s*\d+\s*(?:lakh|lac)\s*\+' then v_why := 'deposit_heavy'; end if;
        if (select count(distinct x[1]) from regexp_matches(sub, '(\d{3,5})\s*(?:sq\.?\s?ft|sqft|sft|cpt|carpet|sf)\y', 'gi') x) > 2 then v_why := 'multi_area'; end if;
        if v_bhk is not null and (v_bhk::numeric > 8 or v_bhk::numeric <= 0 or (v_bhk::numeric * 2) <> floor(v_bhk::numeric * 2)) then v_why := 'bad_bhk'; end if;
        v_comm := sub ~* 'commercial|showroom|\yshop\y|\yoffice|godown|warehouse|restaurant|\yclinic\y|\yotla\y|nursing\s+home';
        if v_bhk is not null and v_comm then v_why := 'bhk_and_commercial'; end if;
        v_res := not v_comm;
        if v_bhk is null and not v_comm and not (sub ~* 'flat|apartment|bedroom|\yroom\y|studio|villa|bungalow|row\s*house|penthouse|duplex|\yrk\y') then v_why := coalesce(v_why,'type_unknown'); end if;
        if v_intent is null and v_why is null then null; end if;

        v_sale := sub ~* 'for\s+sale|on\s+sale|\ysale\y|\yselling\y|outright|resale';
        v_rent := sub ~* 'for\s+rent|on\s+rent|\yrent\y|\yrental\y|\ylease\y|\yleased\y|\yleasing\y';
        v_cr := (regexp_match(pseg, '(\d+(?:\.\d+)?)\s*(?:cr|crore|crs)\y', 'i'))[1];
        v_lakh := (regexp_match(pseg, '(\d+(?:\.\d+)?)\s*(?:lacs?|lakhs?|lakh|lack|l)\y', 'i'))[1];
        v_k := (regexp_match(pseg, '(\d+(?:\.\d+)?)\s*k\y', 'i'))[1];
        v_bare := (regexp_match(pseg, '\yrent\y\s*[:\-]?\s*(?:rs\.?|inr)?\s*\u20b9?\s*(\d{4,7})\y', 'i'))[1];
        if v_sale and v_rent then
          v_why := coalesce(v_why, 'sale_and_rent');
          v_intent := null;
        elsif v_sale then v_intent := 'sale';
        elsif v_rent then v_intent := 'rent';
        elsif v_cr is not null then v_intent := 'sale';
        elsif v_k is not null then v_intent := 'rent';
        else v_intent := null; end if;
        v_price := null; v_unit := null; v_praw := null;
        if v_intent = 'sale' then
          if v_cr is not null then v_price := v_cr::numeric * 10000000; v_unit := 'total'; v_praw := v_cr || ' cr';
          elsif v_lakh is not null then v_price := v_lakh::numeric * 100000; v_unit := 'total'; v_praw := v_lakh || ' lakh'; end if;
          if v_price is not null and (v_price < 1000000 or v_price > 1000000000) then v_price := null; end if;
        elsif v_intent = 'rent' then
          if v_bare is not null then v_price := v_bare::numeric; v_unit := 'monthly'; v_praw := 'rent ' || v_bare;
          elsif v_lakh is not null then v_price := v_lakh::numeric * 100000; v_unit := 'monthly'; v_praw := v_lakh || ' lakh';
          elsif v_k is not null then v_price := v_k::numeric * 1000; v_unit := 'monthly'; v_praw := v_k || 'k'; end if;
          if v_price is not null and (v_price < 5000 or v_price > 2000000 or (v_bhk is not null and v_price > 800000)) then v_price := null; end if;
        end if;
        v_area := (regexp_match(sub, '(\d{3,5})\s*(?:sq\.?\s?ft|sqft|sft|cpt|carpet|sf)\y', 'i'))[1];
        v_loc := null; v_bldg := null;
        if v_why is null and v_intent is not null and v_price is not null and (v_bhk is not null or v_area is not null) then
        select coalesce(lr.canonical_locality, lr.sub_locality) into v_loc
        from locality_reference lr
        where length(coalesce(lr.canonical_locality, lr.sub_locality)) >= 4
          and (
            (lr.canonical_locality is not null
              and sub ~* ('\y' || regexp_replace(lr.canonical_locality, '[^A-Za-z0-9 ]', '', 'g') || '\y'))
            or (lr.sub_locality is not null
              and sub ~* ('\y' || regexp_replace(lr.sub_locality, '[^A-Za-z0-9 ]', '', 'g') || '\y'))
          )
        order by length(coalesce(lr.canonical_locality, lr.sub_locality)) desc limit 1;
        -- A building name often sits on the line the locality is on, so a
        -- segment-local search misses it. Fall back to the whole message
        -- before giving up on the locality.
        if v_loc is null then
          select coalesce(lr.canonical_locality, lr.sub_locality) into v_loc
          from locality_reference lr
          where length(coalesce(lr.canonical_locality, lr.sub_locality)) >= 4
            and (
              (lr.canonical_locality is not null
                and norm ~* ('\y' || regexp_replace(lr.canonical_locality, '[^A-Za-z0-9 ]', '', 'g') || '\y'))
              or (lr.sub_locality is not null
                and norm ~* ('\y' || regexp_replace(lr.sub_locality, '[^A-Za-z0-9 ]', '', 'g') || '\y'))
            )
          order by length(coalesce(lr.canonical_locality, lr.sub_locality)) desc limit 1;
        end if;

        -- Out-of-market rows are labelled, never dropped: a locality outside
        -- Mumbai today may be legitimate inventory when the network widens.
        v_out := false;
        if v_loc is not null then
          v_out := not exists (
            select 1 from locality_reference lr
            where (lr.canonical_locality = v_loc or lr.sub_locality = v_loc)
              and lr.city = 'Mumbai'
          );
        end if;

        if v_loc is null then
        select b.canonical_name into v_bldg from rx_bldg3 b
        where b.name_lc = any (array(
          select array_to_string(w.a[i:i+n-1], ' ')
          from (select regexp_split_to_array(btrim(regexp_replace(lower(regexp_replace(sub,'[^A-Za-z0-9 ]+',' ','g')),'\s+',' ','g')), ' ') a) w,
               generate_series(1, 400) i, generate_series(1,4) n
          where i <= array_length(w.a,1) and i+n-1 <= array_length(w.a,1)))
        order by b.len desc limit 1;
        end if;
        end if;
        v_title := null;
        if v_intent is not null and (v_loc is not null or v_bldg is not null) then
          v_title := coalesce(v_bhk || ' BHK', case when v_comm then 'Commercial' end, 'Property')
            || ' for ' || initcap(v_intent) || ' in ' || coalesce(v_bldg, v_loc);
        end if;
        v_card := case when v_intent is null then null when v_comm then (case when v_intent='sale' then 'commercial_sale' else 'commercial_rent' end) else v_intent end;
        if v_why is null and v_card is not null and v_title is not null and v_price is not null and (v_bhk is not null or v_area is not null) then
          if p_apply and exists (select 1 from regex_public_listings_v6 d where d.card_type=v_card and d.price=v_price and coalesce(d.bhk,-1)=coalesce(v_bhk::numeric,-1) and coalesce(d.area_sqft,-1)=coalesce(v_area::numeric,-1) and coalesce(d.building_name,'')=coalesce(v_bldg,'') and coalesce(d.locality_resolved,'')=coalesce(v_loc,'')) then
            v_why := 'dup';
          elsif p_apply then
            insert into regex_public_listings_v6
              (raw_message_id, card_type, tenant_id, summary_title, bhk, price, price_unit,
               price_per_sqft, price_raw_text, intent, asset_type, property_type, micro_market,
               locality_raw, locality_resolved, building_name, area_sqft, first_seen, last_seen,
               market_out_of_scope)
            values (m.id, v_card, m.tenant_id, v_title, v_bhk::numeric, v_price, v_unit,
               case when v_unit='total' and v_area is not null and v_area::numeric > 0 then round(v_price / v_area::numeric) end,
               v_praw, v_intent, case when v_comm then 'commercial' else 'residential' end,
               case when v_bhk is not null then 'flat' when v_comm then 'commercial' else null end,
               v_loc, v_loc, v_loc, v_bldg, v_area::numeric, m.msg_ts, m.msg_ts, v_out)
            returning id into new_id;
            insert into regex_listing_sources_v6 (listing_id, raw_message_id, tenant_id) values (new_id, m.id, m.tenant_id);
          end if;
          if v_why is distinct from 'dup' then
          raw_id := m.id; seg_no := n_seg; action := case when p_apply then 'inserted' else 'would_insert' end;
          card_type := v_card; title := v_title; price := v_price; price_unit := v_unit; bhk := v_bhk;
          area_sqft := v_area; locality := v_loc; building := v_bldg; why := null;
          market_out_of_scope := v_out;
          return next;
          end if;
        end if;
      end loop;
    end loop;
    if p_apply then
      insert into regex_listing_sources_v6 (listing_id, raw_message_id, tenant_id)
      select 0, m.id, m.tenant_id where not exists (select 1 from regex_listing_sources_v6 s where s.raw_message_id = m.id);
    end if;
  end loop;
end;
$function$

