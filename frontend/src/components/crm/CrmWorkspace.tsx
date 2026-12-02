"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  fetchJSON,
  createCrmInventory,
  createCrmInventoryField,
  getCrmInventory,
  getCrmInventoryFields,
  importCrmInventory,
  updateCrmInventory,
  type CrmInventoryField,
  type CrmInventoryItem,
} from "@/lib/api";
import { getAccessToken } from "@/lib/auth";
import { Badge } from "@/components/ui/badge";

const stages = ["New", "In talks", "Visit", "Closed"] as const;
const legacyStages: Record<string, (typeof stages)[number]> = { "Follow up": "In talks", Negotiation: "In talks", Viewing: "Visit" };
type Stage = typeof stages[number];
type Draft = Record<string, string | number | boolean>;

const baseFields: Array<[keyof CrmInventoryItem, string]> = [
  ["building_name", "Property name"], ["location", "Location"], ["transaction_type", "Transaction"],
  ["asset_type", "Asset type"], ["bhk", "BHK"], ["area_sqft", "Area (sq ft)"], ["quote", "Quote"],
  ["furnishing", "Furnishing"], ["availability", "Availability"], ["contact_name", "Contact name"],
  ["contact_number", "Contact number"], ["notes", "Notes"],
];

function stageOf(row: CrmInventoryItem): Stage {
  const value = String(row.custom_fields?.workflow_stage || "");
  if (legacyStages[value]) return legacyStages[value];
  return stages.includes(value as Stage) ? value as Stage : "New";
}

function dueOf(row: CrmInventoryItem) {
  const date = String(row.custom_fields?.follow_up_date || "");
  return Boolean(date && date <= new Date().toISOString().slice(0, 10) && stageOf(row) !== "Closed");
}

function titleOf(row: CrmInventoryItem) {
  const named = row.building_name?.trim() || row.location?.trim();
  if (named) return named;
  const raw = String((row as { notes?: string }).notes || "").replace(/\s+/g, " ").trim();
  return raw ? (raw.length > 80 ? `${raw.slice(0, 80)}…` : raw) : "Untitled property";
}

function hasName(row: CrmInventoryItem) {
  return Boolean(row.building_name?.trim() || row.location?.trim());
}

function rawOf(row: CrmInventoryItem) {
  return String(row.notes || "").trim();
}

function chipsOf(row: CrmInventoryItem) {
  return [row.building_name, row.location, row.transaction_type, row.asset_type, row.bhk && `${row.bhk} BHK`, row.area_sqft && `${row.area_sqft} sq ft`, row.quote, row.furnishing, row.availability, row.floor && `Floor ${row.floor}`]
    .filter(Boolean).map(String);
}

function shareUrl(row: CrmInventoryItem) {
  const summary = [titleOf(row), row.location, row.bhk && `${row.bhk} BHK`, row.area_sqft && `${row.area_sqft} sq ft`, row.quote].filter(Boolean).join(" · ");
  return `https://wa.me/?text=${encodeURIComponent(`Hi, sharing this property with you:\n${summary}`)}`;
}

function inputType(field: CrmInventoryField) {
  if (field.field_type === "date") return "date";
  if (field.field_type === "number" || field.field_type === "currency") return "number";
  if (field.field_type === "checkbox") return "checkbox";
  return "text";
}

export default function CrmWorkspace() {
  const [rows, setRows] = useState<CrmInventoryItem[]>([]);
  const [fields, setFields] = useState<CrmInventoryField[]>([]);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<"pipeline" | "records">("pipeline");
  const [stageFilter, setStageFilter] = useState<Stage | "all">("all");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [photos, setPhotos] = useState<Array<{ id: number; url: string }>>([]);
  const [photoError, setPhotoError] = useState("");
  const [photoBusy, setPhotoBusy] = useState(false);
  const [editing, setEditing] = useState<CrmInventoryItem | null>(null);
  const [draft, setDraft] = useState<Draft>({});
  const [newField, setNewField] = useState("");
  const [newFieldType, setNewFieldType] = useState<CrmInventoryField["field_type"]>("text");
  const [newFieldOptions, setNewFieldOptions] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const [adding, setAdding] = useState(false);
  const [addText, setAddText] = useState("");

  async function load() {
    setLoading(true);
    try {
      const [inventory, customFields] = await Promise.all([getCrmInventory(query), getCrmInventoryFields()]);
      setRows(inventory);
      setFields(customFields);
      setError("");
    } catch {
      setError("Private inventory could not be loaded. Try refreshing the workspace.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, [query]);

  const visibleRows = useMemo(() => rows.filter(row => stageFilter === "all" || stageOf(row) === stageFilter), [rows, stageFilter]);
  const dueCount = useMemo(() => rows.filter(dueOf).length, [rows]);
  const activeCount = useMemo(() => rows.filter(row => !["New", "Closed"].includes(stageOf(row))).length, [rows]);
  const grouped = useMemo(() => stages.map(stage => ({ stage, rows: visibleRows.filter(row => stageOf(row) === stage) })), [visibleRows]);

  function openEditor(row: CrmInventoryItem) {
    const values: Draft = {};
    for (const [key] of baseFields) values[key] = row[key] == null ? "" : row[key] as string | number | boolean;
    for (const field of fields) values[field.field_key] = row.custom_fields?.[field.field_key] ?? "";
    values.workflow_stage = stageOf(row);
    values.follow_up_date = row.custom_fields?.follow_up_date ?? "";
    values.visibility = row.custom_fields?.visibility ?? "private";
    setPhotos([]); setPhotoError("");
    setEditing(row);
    setDraft(values);
    setMessage("");
    setError("");
  }

  useEffect(() => () => { photos.forEach(photo => URL.revokeObjectURL(photo.url)); }, [photos]);

  async function loadPhotos() {
    if (!editing) return;
    setPhotoBusy(true); setPhotoError("");
    const loaded: Array<{ id: number; url: string }> = [];
    try {
      const metadata = await fetchJSON<{ photos: Array<{ id: number; url: string }> }>(`/crm/inventory/${editing.id}/photos`);
      const token = await getAccessToken();
      const tenant = localStorage.getItem("propai_active_tenant") || "";
      for (const photo of metadata.photos) {
        const response = await fetch(photo.url, { headers: { Authorization: `Bearer ${token}`, "X-Tenant-Id": tenant }, cache: "no-store" });
        if (!response.ok) throw new Error("Photo unavailable");
        loaded.push({ id: photo.id, url: URL.createObjectURL(await response.blob()) });
      }
      setPhotos(loaded);
    } catch { loaded.forEach(photo => URL.revokeObjectURL(photo.url)); setPhotoError("Private photos could not be loaded. Try again."); }
    finally { setPhotoBusy(false); }
  }

  useEffect(() => { if (editing) void loadPhotos(); }, [editing?.id]);

  function closeEditor() {
    setEditing(null);
    setDraft({});
  }

  function setValue(key: string, value: string | number | boolean) {
    setDraft(current => ({ ...current, [key]: value }));
  }

  async function saveRecord() {
    if (!editing) return;
    setBusy(true);
    try {
      const basePayload: Record<string, unknown> = {};
      for (const [key] of baseFields) basePayload[key] = draft[key] ?? "";
      const customFields = { ...(editing.custom_fields || {}) } as Record<string, string | number | boolean>;
      for (const field of fields) customFields[field.field_key] = draft[field.field_key] ?? "";
      customFields.workflow_stage = String(draft.workflow_stage || "New");
      customFields.follow_up_date = String(draft.follow_up_date || "");
      customFields.visibility = String(draft.visibility || "private") === "shared" ? "shared" : "private";
      const saved = await updateCrmInventory(editing.id, { ...basePayload, custom_fields: customFields });
      setRows(current => current.map(row => row.id === saved.id ? saved : row));
      setEditing(saved);
      setMessage("Record saved.");
      setError("");
    } catch {
      setError("This record could not be saved. Check the fields and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function addRow() {
    const text = addText.trim();
    if (text.length < 4) { setError("Paste or type the listing first."); return; }
    setBusy(true);
    try {
      const row = await createCrmInventory({ building_name: "", location: "", notes: text, custom_fields: { workflow_stage: "New", visibility: "private" } });
      setRows(current => [row, ...current]);
      setAdding(false); setAddText("");
      openEditor(row);
      setView("pipeline");
      setMessage("Saved. Your text is kept exactly as you wrote it.");
      setError("");
    } catch {
      setError("The listing could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function addField(event: React.FormEvent) {
    event.preventDefault();
    if (!newField.trim()) return;
    setBusy(true);
    try {
      const field = await createCrmInventoryField({ label: newField, field_type: newFieldType, options: newFieldOptions.split(",").map(item => item.trim()).filter(Boolean) });
      setFields(current => [...current.filter(item => item.field_key !== field.field_key), field]);
      if (editing) setValue(field.field_key, "");
      setNewField("");
      setNewFieldOptions("");
      setMessage(`${field.label} is now available on every private record.`);
    } catch {
      setError("That custom field could not be added.");
    } finally {
      setBusy(false);
    }
  }

  async function importFile(file?: File) {
    if (!file) return;
    setBusy(true);
    try {
      const result = await importCrmInventory(file);
      setMessage(`${result.imported} private records imported${result.rejected.length ? ` · ${result.rejected.length} skipped` : ""}.`);
      await load();
    } catch {
      setError("That file could not be imported. Use CSV, TSV, JSON, or Excel.");
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return <main className="min-h-[calc(100vh-5rem)] bg-[var(--bg-base)] px-4 py-6 text-[var(--text-primary)] sm:px-6 lg:px-10">
    <div className="mx-auto max-w-[1500px]">
      <header className="flex flex-col gap-5 border-b border-[var(--border-subtle)] pb-6 lg:flex-row lg:items-end lg:justify-between">
        <div><h1 className="text-3xl font-semibold tracking-[-0.03em] sm:text-4xl">Inventory</h1></div>
        <div className="flex flex-wrap gap-2"><button type="button" onClick={() => setAdding(value => !value)} disabled={busy} className="rounded-lg bg-[var(--signal-dim)] px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">Add property</button><input ref={fileRef} type="file" accept=".csv,.tsv,.json,.xlsx,.xls" className="hidden" onChange={event => void importFile(event.target.files?.[0])} /></div>
      </header>


      <section className="mt-5 flex flex-col gap-3 rounded-xl border border-[var(--border-strong)] bg-[var(--surface-raised)] p-3 sm:flex-row sm:items-center sm:justify-between"><div className="flex gap-1 rounded-lg bg-[var(--bg-base)] p-1"><button type="button" onClick={() => setView("pipeline")} className={`rounded-md px-3 py-1.5 text-xs font-semibold ${view === "pipeline" ? "bg-[var(--accent)] text-[var(--accent-foreground)]" : "text-[var(--text-secondary)]"}`}>Pipeline</button><button type="button" onClick={() => setView("records")} className={`rounded-md px-3 py-1.5 text-xs font-semibold ${view === "records" ? "bg-[var(--accent)] text-[var(--accent-foreground)]" : "text-[var(--text-secondary)]"}`}>All records</button></div><label className="block w-full sm:max-w-sm"><span className="sr-only">Search private records</span><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search properties, locations, or contacts" className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2 text-sm outline-none focus:border-[var(--signal-dim)]" /></label></section>

      {message && <p role="status" className="mt-4 rounded-lg border border-[var(--signal-dim)]/40 bg-[var(--signal-dim)]/10 px-4 py-3 text-sm">{message}</p>}{error && <p role="alert" className="mt-4 rounded-lg border border-[var(--amber)]/40 bg-[var(--amber)]/10 px-4 py-3 text-sm">{error}</p>}

      {adding && <section className="mt-5 rounded-xl border border-[var(--signal-dim)]/45 bg-[var(--surface-raised)] p-4"><label className="block"><span className="mb-1.5 block text-sm font-semibold">Paste or type the listing</span><textarea value={addText} onChange={event => setAddText(event.target.value)} rows={6} placeholder="2 BHK, Ten BKC, 1.6 lakh, semi-furnished..." className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-3 text-base outline-none focus:border-[var(--signal-dim)]" /></label><div className="mt-3 flex gap-2"><button type="button" onClick={() => void addRow()} disabled={busy} className="rounded-lg bg-[var(--signal-dim)] px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Saving…" : "Save"}</button><button type="button" onClick={() => { setAdding(false); setAddText(""); }} className="rounded-lg border border-[var(--border-strong)] px-4 py-2.5 text-sm font-semibold">Cancel</button></div></section>}

      {editing && <section className="mt-5 rounded-xl border border-[var(--signal-dim)]/45 bg-[var(--surface-raised)] p-4 sm:p-5"><div className="flex items-start justify-between gap-3"><h2 className="min-w-0 text-base font-semibold">{hasName(editing) ? titleOf(editing) : "Listing"}</h2><button type="button" onClick={closeEditor} className="shrink-0 rounded-md border border-[var(--border-strong)] px-3 py-1.5 text-xs font-semibold">Close</button></div>
        <label className="mt-4 block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">Original text</span><textarea value={String(draft.notes ?? "")} onChange={event => setValue("notes", event.target.value)} rows={8} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-3 text-base leading-relaxed outline-none focus:border-[var(--signal-dim)]" /></label>
        {photos.length > 0 && <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">{photos.map((photo, index) => <a key={photo.id} href={photo.url} target="_blank" rel="noreferrer" className="rounded-lg border border-[var(--border-subtle)] p-1"><img src={photo.url} alt={`Property photo ${index + 1}`} className="h-40 w-full rounded-md object-cover" /></a>)}</div>}
        {photoBusy && <p className="mt-3 text-xs text-[var(--text-secondary)]">Loading photos…</p>}{photoError && <p role="alert" className="mt-2 text-xs text-red-500">{photoError}</p>}
        {chipsOf(editing).length > 0 && <div className="mt-4 flex flex-wrap gap-1.5">{chipsOf(editing).map((chip, index) => <span key={index} className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-base)] px-2.5 py-1 text-xs text-[var(--text-secondary)]">{chip}</span>)}</div>}
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3"><label className="block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">Stage</span><select value={String(draft.workflow_stage || "New")} onChange={event => setValue("workflow_stage", event.target.value)} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2.5 text-sm">{stages.map(stage => <option key={stage}>{stage}</option>)}</select></label><label className="block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">Next follow-up</span><input type="date" value={String(draft.follow_up_date || "")} onChange={event => setValue("follow_up_date", event.target.value)} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2.5 text-sm" /></label><label className="block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">Visibility</span><select value={String(draft.visibility || "private")} onChange={event => setValue("visibility", event.target.value)} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2.5 text-sm"><option value="private">Private</option><option value="shared">Share with PropAI brokers</option></select></label></div>
        {String(draft.visibility) === "shared" && <p className="mt-2 text-xs text-[var(--text-secondary)]">Every PropAI broker can find this listing in pool search, with the contact on this card. Switch back to Private any time.</p>}
        <details className="mt-4 rounded-lg border border-[var(--border-subtle)] p-3"><summary className="cursor-pointer text-sm font-semibold">Edit details</summary><div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">{baseFields.filter(([key]) => key !== "notes").map(([key, label]) => <label key={String(key)} className="block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">{label}</span><input value={String(draft[key] ?? "")} onChange={event => setValue(String(key), event.target.value)} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2 text-sm outline-none focus:border-[var(--signal-dim)]" /></label>)}{fields.map(field => <label key={field.field_key} className="block"><span className="mb-1.5 block text-xs font-semibold text-[var(--text-secondary)]">{field.label}</span><input type={inputType(field)} checked={field.field_type === "checkbox" ? Boolean(draft[field.field_key]) : undefined} value={field.field_type === "checkbox" ? undefined : String(draft[field.field_key] ?? "")} onChange={event => setValue(field.field_key, field.field_type === "checkbox" ? event.target.checked : event.target.value)} className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--bg-base)] px-3 py-2 text-sm outline-none focus:border-[var(--signal-dim)]" /></label>)}</div></details>
        <div className="mt-4 flex justify-end"><button type="button" onClick={() => void saveRecord()} disabled={busy} className="w-full rounded-lg bg-[var(--signal-dim)] px-4 py-3 text-sm font-semibold text-white disabled:opacity-50 sm:w-auto">{busy ? "Saving…" : "Save"}</button></div></section>}

      {view === "pipeline" ? <section className="mt-6"><div className="mb-4 flex flex-wrap gap-2">{["all", ...stages].map(stage => <button type="button" key={stage} onClick={() => setStageFilter(stage as Stage | "all")} className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${stageFilter === stage ? "border-[var(--signal-dim)] bg-[var(--signal-dim)]/15 text-[var(--accent-text-on-light)]" : "border-[var(--border-subtle)] text-[var(--text-secondary)]"}`}>{stage === "all" ? "All stages" : stage}</button>)}</div><div className="grid gap-4 overflow-x-auto pb-3 md:grid-cols-2 xl:grid-cols-5">{grouped.map(group => <div key={group.stage} className="min-w-[245px] rounded-xl border border-[var(--border-strong)] bg-[var(--surface-raised)]"><div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-3 py-3"><h2 className="text-sm font-semibold">{group.stage}</h2><span className="text-xs text-[var(--text-secondary)]">{group.rows.length}</span></div><div className="space-y-2 p-2">{loading ? <><div className="h-28 animate-pulse rounded-lg bg-[var(--border-subtle)]" /><div className="h-24 animate-pulse rounded-lg bg-[var(--border-subtle)]" /></> : group.rows.length === 0 ? <p className="px-2 py-6 text-center text-xs text-[var(--text-secondary)]">No records here</p> : group.rows.slice(0, 20).map(row => <article key={row.id} className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-base)] p-3"><button type="button" onClick={() => openEditor(row)} className="block w-full text-left"><div className="flex items-start justify-between gap-2">{hasName(row) ? <h3 className="min-w-0 truncate text-sm font-semibold">{titleOf(row)}</h3> : <p className="min-w-0 line-clamp-4 whitespace-pre-line text-sm">{rawOf(row) || "No text yet"}</p>}{dueOf(row) && <span className="shrink-0 text-[10px] font-semibold text-[var(--amber)]">Due</span>}</div>{hasName(row) && rawOf(row) && <p className="mt-1 line-clamp-3 whitespace-pre-line text-xs text-[var(--text-secondary)]">{rawOf(row)}</p>}{chipsOf(row).length > 0 && <p className="mt-2 truncate text-[11px] text-[var(--text-secondary)]">{[row.bhk && `${row.bhk} BHK`, row.area_sqft && `${row.area_sqft} sq ft`, row.quote].filter(Boolean).join(" · ")}</p>}</button><div className="mt-3 flex items-center justify-between gap-2"><select aria-label={`Move ${titleOf(row)}`} value={stageOf(row)} onChange={event => void updateCrmInventory(row.id, { custom_fields: { ...(row.custom_fields || {}), workflow_stage: event.target.value } }).then(saved => setRows(current => current.map(item => item.id === saved.id ? saved : item))).catch(() => setError("The stage could not be saved."))} className="min-w-0 flex-1 rounded-md border border-[var(--border-subtle)] bg-[var(--surface-raised)] px-2 py-1.5 text-xs"><option>New</option><option>Follow up</option><option>Viewing</option><option>Negotiation</option><option>Closed</option></select><a href={shareUrl(row)} target="_blank" rel="noreferrer" className="text-xs font-semibold text-[var(--accent-text-on-light)]">Share</a></div></article>)}</div></div>)}</div></section> : <section className="mt-6 overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--surface-raised)]"><div className="overflow-x-auto"><table className="min-w-[900px] w-full text-left text-sm"><thead className="border-b border-[var(--border-subtle)] text-xs uppercase tracking-wide text-[var(--text-secondary)]"><tr><th className="px-4 py-3 font-semibold">Property</th><th className="px-4 py-3 font-semibold">Location</th><th className="px-4 py-3 font-semibold">Details</th><th className="px-4 py-3 font-semibold">Custom fields</th><th className="px-4 py-3 font-semibold">Stage</th><th className="px-4 py-3 font-semibold">Action</th></tr></thead><tbody>{loading ? [1, 2, 3, 4].map(item => <tr key={item} className="border-b border-[var(--border-subtle)]"><td colSpan={6} className="px-4 py-4"><div className="h-5 animate-pulse rounded bg-[var(--border-subtle)]" /></td></tr>) : visibleRows.map(row => <tr key={row.id} className="border-b border-[var(--border-subtle)] last:border-0"><td className="px-4 py-3 font-semibold"><button type="button" onClick={() => openEditor(row)} className="text-left hover:text-[var(--accent-text-on-light)]">{titleOf(row)}</button></td><td className="px-4 py-3 text-[var(--text-secondary)]">{row.location || "—"}</td><td className="px-4 py-3 text-[var(--text-secondary)]">{[row.bhk && `${row.bhk} BHK`, row.area_sqft && `${row.area_sqft} sq ft`, row.quote].filter(Boolean).join(" · ") || "—"}</td><td className="max-w-[260px] px-4 py-3 text-xs text-[var(--text-secondary)]">{fields.map(field => row.custom_fields?.[field.field_key] ? `${field.label}: ${row.custom_fields[field.field_key]}` : "").filter(Boolean).join(" · ") || "—"}</td><td className="px-4 py-3"><select aria-label={`Stage for ${titleOf(row)}`} value={stageOf(row)} onChange={event => void updateCrmInventory(row.id, { custom_fields: { ...(row.custom_fields || {}), workflow_stage: event.target.value } }).then(saved => setRows(current => current.map(item => item.id === saved.id ? saved : item))).catch(() => setError("The stage could not be saved."))} className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-base)] px-2 py-1.5 text-xs"><option>New</option><option>Follow up</option><option>Viewing</option><option>Negotiation</option><option>Closed</option></select></td><td className="px-4 py-3"><a href={shareUrl(row)} target="_blank" rel="noreferrer" className="font-semibold text-[var(--accent-text-on-light)]">WhatsApp</a></td></tr>)}</tbody></table>{!loading && visibleRows.length === 0 && <p className="p-10 text-center text-sm text-[var(--text-secondary)]">No private records match this search.</p>}</div></section>}
    </div>
  </main>;
}
