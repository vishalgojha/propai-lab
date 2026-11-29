-- Rollback for supabase/migrations_draft/delete_workspace_atomic.sql + delete_workspace_atomic_guards.sql.
-- Dropping the function alone is NOT enough: the guard triggers (zz_org_guard_*) on registry tables must go first.
do $$ declare r record; begin
  for r in select c.relname tbl, t.tgname from pg_trigger t join pg_class c on c.oid = t.tgrelid
           join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and t.tgname like 'zz_org_guard_%' and not t.tgisinternal loop
    execute format('drop trigger if exists %I on public.%I', r.tgname, r.tbl);
  end loop;
end $$;
drop function if exists public.delete_workspace_atomic(uuid, uuid, jsonb, text[], text[], boolean);
drop function if exists public.account_deletion_user_precheck(uuid, uuid[]);
drop function if exists public.install_org_guards(jsonb);
drop function if exists public._require_org_exists();
drop function if exists public._recompute_jid_profile(text);
drop function if exists public._jwt_sub(text);
drop view if exists public._jid_index_eligible;
