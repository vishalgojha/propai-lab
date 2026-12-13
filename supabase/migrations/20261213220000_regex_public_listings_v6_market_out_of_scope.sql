-- The live database already carries this column; it was added by hand and no
-- migration ever created it, so a database built from this repo disagreed with
-- production. Idempotent so both converge.
ALTER TABLE public.regex_public_listings_v6
  ADD COLUMN IF NOT EXISTS market_out_of_scope boolean NOT NULL DEFAULT false;
