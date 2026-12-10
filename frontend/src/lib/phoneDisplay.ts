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
 * Sender numbers in group lists are stored as a bare national number and the
 * country lives on the WhatsApp jid (91XXXXXXXXXX@s.whatsapp.net). Show the
 * country the jid actually carries. Never infer a prefix from the number.
 */
export function formatSenderWithJid(phone: string | null | undefined, jid: string | null | undefined): string {
  const local = digitsOnly(phone);
  const jidText = String(jid ?? "");
  // A LID is a WhatsApp-internal id: its digits are not a country code.
  if (jidText.includes("@") && !/@(s\.whatsapp\.net|c\.us)$/.test(jidText)) return "";
  const jidDigits = digitsOnly(jidText.split("@")[0]);
  if (local.length === 10) {
    if (jidDigits.length >= 11 && jidDigits.endsWith(local)) {
      const cc = jidDigits.slice(0, jidDigits.length - 10);
      return `+${cc} ${groupIndian(local)}`;
    }
    return `${local} (country not stored)`;
  }
  if (local.length >= 11) return formatPhoneWithCountry(local) || `+${local}`;
  return String(phone ?? "").trim();
}

/** Full international digits for a direct-message link, country taken from the jid. */
export function senderDialNumber(phone: string | null | undefined, jid: string | null | undefined): string {
  const local = digitsOnly(phone);
  const jidText = String(jid ?? "");
  if (jidText.includes("@") && !/@(s\.whatsapp\.net|c\.us)$/.test(jidText)) return "";
  const jidDigits = digitsOnly(jidText.split("@")[0]);
  if (local.length === 10 && jidDigits.length >= 11 && jidDigits.endsWith(local)) {
    return jidDigits.slice(0, jidDigits.length - 10) + local;
  }
  if (local.length >= 11) return local;
  return "";
}

/** Exact same stored sender digits only. No cross-country or last-10 equivalence. */
export function sameSenderIdentity(a: string, b: string): boolean {
  const x = digitsOnly(a), y = digitsOnly(b);
  return x.length >= 10 && x === y;
}
