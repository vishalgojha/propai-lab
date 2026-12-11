import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { logToolCall } from "../data.ts";
import { supabase } from "../supabase.ts";
import { changeShare, listPosts, submitPost } from "../submittedPosts.ts";
import type { ToolContext } from "../types.js";

function textResponse(text: string, structured?: unknown) {
  return { content: [{ type: "text" as const, text }], structuredContent: structured as Record<string, unknown> | undefined };
}

function sharingEnabled() {
  return String(process.env.BROKER_PROPERTY_CROSS_SEARCH_ENABLED || "").toLowerCase() === "true";
}

function scope(context: ToolContext) {
  const tenantId = String(context.user?.tenant_id || "").trim();
  if (!tenantId) throw new Error("Authenticated organization scope is required");
  return { tenantId, actor: String(context.user?.id || ""), brokerId: context.user?.broker_id || context.user?.id };
}

export function registerSubmittedPostTools(server: McpServer, context: ToolContext) {
  server.registerTool("raw_post_submit", {
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
    description:
      "Save ONE raw property post the broker pasted, in their own PropAI workspace. Not WhatsApp capture: no group selection or consent applies, and nothing is extracted, matched or sent. Private by default. Only set share to brokers if the broker said they want other PropAI brokers to find this post. Ask the broker before saving; confirmed must be true only after they agreed.",
    inputSchema: {
      text: z.string().min(1).max(20000).describe("The post exactly as the broker pasted it"),
      poster_name: z.string().max(200).optional().describe("Who posted it, as the broker says (unverified)"),
      poster_phone: z.string().max(64).optional().describe("Poster's number as the broker says (unverified, not shown to other brokers)"),
      note: z.string().max(1000).optional(),
      share: z.enum(["private", "brokers"]).optional().default("private"),
      confirmed: z.boolean().describe("True only after the broker explicitly agreed to save this post"),
    },
  }, async (input) => {
    const s = scope(context);
    await logToolCall(s.brokerId, "raw_post_submit", { share: input.share, length: input.text.length }, s.tenantId);
    try {
      const out = await submitPost(supabase as any, { tenantId: s.tenantId, actor: s.actor, text: input.text, posterName: input.poster_name, posterPhone: input.poster_phone, note: input.note, share: input.share, confirmed: input.confirmed, via: "mcp", sharingEnabled: sharingEnabled() });
      const where = out.post.share_scope === "brokers" ? "shared with other PropAI brokers" : "private to this workspace";
      const note = (out as any).share_failed ? " Sharing did not go through, so it is private. Try sharing again later." : "";
      return textResponse(`${out.idempotent_replay ? "Already saved" : "Saved"} as post ${out.post.id}, ${where}. Nothing was extracted or sent.${note}`, out);
    } catch (e) {
      return textResponse(`Not saved: ${(e as Error).message}`, { ok: false });
    }
  });

  server.registerTool("raw_post_list", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "List this workspace's own submitted posts (not captured group messages), newest first, with whether each is private or shared with other PropAI brokers. Optional text filter.",
    inputSchema: { q: z.string().max(100).optional(), limit: z.number().int().min(1).max(50).optional().default(20) },
  }, async (input) => {
    const s = scope(context);
    await logToolCall(s.brokerId, "raw_post_list", { q: input.q, limit: input.limit }, s.tenantId);
    const out = await listPosts(supabase as any, { tenantId: s.tenantId, limit: input.limit, q: input.q });
    const lines = out.posts.map((p: any) => `[${p.id}] ${p.share_scope} · ${p.submitted_at} · ${String(p.text).slice(0, 200)}`);
    return textResponse(out.count ? `${out.count} submitted post(s):\n${lines.join("\n")}` : "No submitted posts match.", out);
  });

  server.registerTool("raw_post_share", {
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    description: "Share one of this workspace's submitted posts with other PropAI brokers, or stop sharing it. Changes who can find the post, so confirmed must be true only after the broker explicitly agreed.",
    inputSchema: { post_id: z.number().int().positive(), shared: z.boolean(), confirmed: z.boolean() },
  }, async (input) => {
    const s = scope(context);
    await logToolCall(s.brokerId, "raw_post_share", { post_id: input.post_id, shared: input.shared }, s.tenantId);
    try {
      const out = await changeShare(supabase as any, { tenantId: s.tenantId, actor: s.actor, postId: input.post_id, shared: input.shared, confirmed: input.confirmed, sharingEnabled: sharingEnabled() });
      return textResponse(out.share_scope === "brokers" ? `Post ${out.post_id} is now shared with other PropAI brokers.` : `Post ${out.post_id} is private again.`, out);
    } catch (e) {
      return textResponse(`Not changed: ${(e as Error).message}`, { ok: false });
    }
  });
}
