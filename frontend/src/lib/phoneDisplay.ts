/** Display-only phone formatting. Never changes what is stored or sent. */
export function digitsOnly(value: string | null | undefined): string {
  return String(value ?? "").replace(/\D+/g, "");
}

function groupIndian(national10: string): string {
  return `${national10.slice(0, 5)} ${national10.slice(5)}`;
}

/** 91 + 10 digits shows as "+91 XXXXX XXXXX"; anything else is returned as typed. */
export function formatPhoneWithCountry(value: string | null | undefined): string {
  const digits = digitsOnly(value);
  if (digits.length === 12 && digits.startsWith("91")) return `+91 ${groupIndian(digits.slice(2))}`;
  return String(value ?? "").trim();
}

/**
 * Signup-typed numbers carry no country field. Show 91+10 with its country,
 * and label every other shape without guessing a country or repairing digits.
 */
export function describeSignupPhone(value: string | null | undefined): string {
  const raw = String(value ?? "").trim();
  const digits = digitsOnly(raw);
  if (digits.length === 12 && digits.startsWith("91")) return `+91 ${groupIndian(digits.slice(2))}`;
  if (digits.length === 10) return `${raw} (10 digits, no country code entered)`;
  return `${raw} (${digits.length} digits, format not recognised)`;
}

/**
 * Group sender numbers arrive in two shapes: a bare national number with the
 * country on a separate jid, or the number itself as a WhatsApp jid
 * (91XXXXXXXXXX@s.whatsapp.net). Use the country only when it is actually
 * stored, never a prefix guessed from the digits. A LID is a WhatsApp-internal
 * id: its digits are not a country code, so it is ignored rather than trusted.
 */
function phoneDigitsAndCountry(phone: string | null | undefined, jid: string | null | undefined) {
  const rawPhone = String(phone ?? "").trim();
  const phoneJid = /@(s\.whatsapp\.net|c\.us)$/.test(rawPhone);
  const local = digitsOnly(phoneJid ? rawPhone.split("@")[0] : rawPhone);
  let country = "";
  const jidText = String(jid ?? "").trim();
  if (/@(s\.whatsapp\.net|c\.us)$/.test(jidText)) {
    const jidDigits = digitsOnly(jidText.split("@")[0]);
    if (local.length === 10 && jidDigits.length >= 11 && jidDigits.endsWith(local)) {
      country = jidDigits.slice(0, jidDigits.length - 10);
    }
  }
  return { local, country, wasJid: phoneJid };
}

/** Display label for a group sender. Empty when no number is known at all. */
export function formatSenderWithJid(phone: string | null | undefined, jid: string | null | undefined): string {
  const { local, country, wasJid } = phoneDigitsAndCountry(phone, jid);
  if (local.length === 10) {
    if (country) return `+${country} ${groupIndian(local)}`;
    // No country stored anywhere: show the digits as they are, with no "+".
    return groupIndian(local);
  }
  if (local.length >= 11 && local.length <= 15) {
    const formatted = formatPhoneWithCountry(local);
    if (formatted !== local) return formatted; // 91 + 10 digits
    // A phone jid always carries a country, so "+" is accurate there. A bare
    // stored number keeps its digits and gets no invented prefix.
    return wasJid ? `+${local}` : local;
  }
  return "";
}

/** Full international digits for a direct-message link, country taken from the jid. */
export function senderDialNumber(phone: string | null | undefined, jid: string | null | undefined): string {
  const { local, country } = phoneDigitsAndCountry(phone, jid);
  if (local.length === 10) return country ? country + local : "";
  if (local.length >= 11 && local.length <= 15) return local;
  return "";
}

/** Exact same stored sender digits only. No cross-country or last-10 equivalence. */
export function sameSenderIdentity(a: string, b: string): boolean {
  const x = digitsOnly(a), y = digitsOnly(b);
  return x.length >= 10 && x === y;
}
