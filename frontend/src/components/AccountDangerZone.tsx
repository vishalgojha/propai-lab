"use client";

import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { fetchJSON } from "@/lib/api";
import { signInWithEmail, signOut } from "@/lib/auth";
import { useAuth } from "@/lib/AuthProvider";

type Entry = { organization_id: string; linked_whatsapp_numbers: number; other_active_members: number };
export type DeletionPreview = {
  can_delete_now: boolean;
  blocked_sole_owner_with_members: Entry[];
  sole_owner_workspaces_requiring_data_policy: Entry[];
  memberships_removed_only: Entry[];
};

export function AccountDangerZone({ initialPreview }: { initialPreview?: DeletionPreview }) {
  const { user } = useAuth();
  const [preview, setPreview] = useState<DeletionPreview | null>(initialPreview ?? null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialPreview) return;
    let live = true;
    fetchJSON<DeletionPreview>("/account/deletion-preview").then((p) => live && setPreview(p)).catch(() => {});
    return () => { live = false; };
  }, [initialPreview]);

  const owned = preview?.sole_owner_workspaces_requiring_data_policy ?? [];
  const blocked = preview?.blocked_sole_owner_with_members ?? [];
  const others = preview?.memberships_removed_only ?? [];
  const numbers = owned.reduce((n, e) => n + e.linked_whatsapp_numbers, 0);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (typed !== "DELETE") { setError("Type DELETE exactly to confirm."); return; }
    setBusy(true);
    try {
      // Fresh sign-in (not a token refresh): the server checks the sign-in time in the token.
      await signInWithEmail((user?.email || "").trim(), password);
      await fetchJSON("/account", { method: "DELETE", body: JSON.stringify({ confirm: "DELETE" }) });
      await signOut();
      window.location.href = "/";
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the account. Nothing further was changed by this screen; try again or contact support.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="danger-zone-title" className="mt-8 rounded-2xl border border-red-500/30 bg-red-500/5 p-5">
      <h2 id="danger-zone-title" className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-red-300">
        <AlertTriangle className="h-4 w-4" aria-hidden /> Danger Zone
      </h2>
      <p className="mt-2 text-sm text-zinc-300">Delete your account and your personal workspace.</p>
      <ul className="mt-3 list-disc space-y-1 pl-5 text-xs leading-5 text-zinc-400">
        <li>This is immediate and permanent. There is no waiting period and it cannot be undone.</li>
        <li>Your own workspace and its stored data (messages, listings, requirements, settings) are deleted.</li>
        {numbers > 0 && <li>{numbers} linked WhatsApp number{numbers === 1 ? "" : "s"} will be logged out and their saved sessions removed.</li>}
        <li>Any paid subscription on your workspace is cancelled immediately.</li>
        {others.length > 0 && <li>Workspaces owned by others are not touched. You are only removed from {others.length} of them.</li>}
        <li>You can sign up again later with a new account; deleted data does not come back.</li>
      </ul>
      {blocked.length > 0 && (
        <p role="alert" className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
          You are the only owner of a workspace that still has {blocked[0].other_active_members} other member{blocked[0].other_active_members === 1 ? "" : "s"}.
          Transfer ownership or remove them first. Delete stays disabled until then.
        </p>
      )}
      {!open ? (
        <button type="button" disabled={!preview || blocked.length > 0} onClick={() => setOpen(true)}
          className="mt-4 rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">
          Delete account
        </button>
      ) : (
        <form onSubmit={submit} className="mt-4 space-y-3">
          <label htmlFor="delete-confirm" className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-500">Type DELETE to confirm</label>
          <input id="delete-confirm" value={typed} onChange={(ev) => setTyped(ev.target.value)} autoComplete="off"
            className="w-full rounded-lg border border-white/10 bg-zinc-800/50 px-3 py-2.5 text-sm text-white outline-none focus:border-red-500/50" />
          <label htmlFor="delete-password" className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-500">Enter your password to sign in again</label>
          <input id="delete-password" type="password" value={password} onChange={(ev) => setPassword(ev.target.value)} autoComplete="current-password"
            className="w-full rounded-lg border border-white/10 bg-zinc-800/50 px-3 py-2.5 text-sm text-white outline-none focus:border-red-500/50" />
          <p className="text-xs text-zinc-500">No password? Sign out, sign in again with your link, then come back within 5 minutes.</p>
          {error && <p role="alert" className="text-xs text-red-300">{error}</p>}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || typed !== "DELETE" || !password}
              className="rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">
              {busy ? "Deleting…" : "Permanently delete my account"}
            </button>
            <button type="button" onClick={() => { setOpen(false); setTyped(""); setPassword(""); setError(null); }}
              className="rounded-lg border border-white/10 px-4 py-2 text-sm text-zinc-300">Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}
