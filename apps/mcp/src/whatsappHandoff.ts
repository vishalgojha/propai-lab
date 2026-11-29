/** One-tap WhatsApp hand-off (same semantics as the REST whatsapp-link endpoint).
 * The link only opens a chat with text ready; the person taps Send. Numbers written in a
 * post or the post's sender are claims, never verified ownership: several candidates
 * require a choice and no link is built until one is picked. No country code is assumed. */
export const LINK_BODY_LIMIT = 1800;
export const EXCERPT_NOTE = "[Excerpt: first part of the original message only]";
const INDIAN_MOBILE = /(?<!\d)(?:\+?91[ .-]?|0)?[6-9]\d{4}[ .-]?\d{5}(?!\d)/g;
const ANY_PHONE_RUN = /\+?\d[\d ().-]{7,}\d/g;

export type Candidate = { index: number; digits: string; phone: string; label: string; basis: string };

function labelSnippet(text: string, start: number, end: number) {
  const masked = text.slice(0, start).replace(ANY_PHONE_RUN, " ") + " CHOICE " + text.slice(end).replace(ANY_PHONE_RUN, " ");
  const at = masked.indexOf("CHOICE");
  return masked.slice(Math.max(0, at - 45), at + 65).replace(/\s+/g, " ").replace("CHOICE", "(this number)").trim();
}

export function candidateNumbers(text: string, senderPhone?: string | null): Candidate[] {
  const body = String(text || "").normalize("NFKC");
  const found: Array<[string, string, string]> = [];
  for (const m of body.matchAll(INDIAN_MOBILE)) {
    const digits = "91" + m[0].replace(/\D/g, "").slice(-10);
    if (!found.some((f) => f[0] === digits)) found.push([digits, labelSnippet(body, m.index!, m.index! + m[0].length), "written_in_post"]);
  }
  const raw = String(senderPhone || "").replace(/\D/g, "");
  const poster = raw.length === 10 ? "91" + raw : raw.length >= 11 && raw.length <= 15 ? raw : "";
  if (poster && !found.some((f) => f[0] === poster)) found.push([poster, "Message poster, not necessarily the property's broker or owner", "message_sender"]);
  return found.map(([digits, label, basis], i) => ({ index: i + 1, digits, phone: "+" + digits, label, basis }));
}

const quoted = (t: string) => t.split(/\r?\n/).map((l) => (l.trim() ? "> " + l : ">")).join("\n");

export function buildLink(digits: string, original: string, reply: string) {
  original = String(original || "").trim();
  reply = String(reply || "").trim();
  let room = LINK_BODY_LIMIT - 2 - reply.length;
  if (room < 80) throw new Error("reply_too_long");
  let truncated = false;
  let q = quoted(original);
  if (q.length > room) {
    truncated = true;
    room -= EXCERPT_NOTE.length + 6;
    let cut = original;
    while (quoted(cut).length > room && cut.length > 1) cut = cut.slice(0, Math.max(1, cut.length - Math.max(10, quoted(cut).length - room))).trimEnd();
    q = "> " + EXCERPT_NOTE + "\n" + quoted(cut + "\u2026");
  }
  const body = q + "\n\n" + reply;
  return {
    whatsapp_link: `https://wa.me/${digits}?text=${encodeURIComponent(body)}`,
    to: "+" + digits,
    prefilled_text: body,
    original_truncated: truncated,
    sent: false,
    note: "Opens WhatsApp with the text ready. Nothing is sent until the person taps Send. The number comes from the post and is not verified ownership.",
  };
}

export function handoffFor(text: string, senderPhone: string | null | undefined, reply: string, numberIndex?: number) {
  const choices = candidateNumbers(text, senderPhone);
  if (!choices.length) return { whatsapp_link: null, reason: "No usable phone number in this message", sent: false };
  if (numberIndex == null && choices.length > 1) {
    return {
      whatsapp_link: null, needs_choice: true, sent: false,
      number_choices: choices.map(({ index, phone, label, basis }) => ({ index, phone, label, basis })),
      next_step: "Ask the person which number to message, then call again with number_index. Never pick one for them.",
    };
  }
  const idx = numberIndex ?? 1;
  const chosen = choices[idx - 1];
  if (!chosen) throw new Error("number_index must be one of the offered numbers");
  return { ...buildLink(chosen.digits, text, reply), recipient: { phone: chosen.phone, label: chosen.label, basis: chosen.basis } };
}
