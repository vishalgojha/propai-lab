// Broker identity switch. Default is HIDDEN: no broker name, id, phone or
// contact redirect is shown on public pages, JSON-LD or public APIs.
// Showing identity needs an explicit env opt-in (PUBLIC_SHOW_BROKER_IDENTITY=1),
// which is only for the owner's chosen "option 1" and is never the default.
export function hideBrokerIdentity(): boolean {
  return process.env.PUBLIC_SHOW_BROKER_IDENTITY !== "1";
}

// Contact redirect: ON when the brokerage WhatsApp destination is configured,
// unless PUBLIC_CONTACT_DISABLED=1. The redirect target is the PropAI
// brokerage number, never the source broker, so this does not reveal broker
// identity. The number only appears in the redirect Location header.
export function publicContactEnabled(): boolean {
  if (process.env.PUBLIC_CONTACT_DISABLED === "1") return false;
  return String(process.env.PROPAI_BROKERAGE_WHATSAPP_PHONE || "").replace(/\D/g, "").length >= 10;
}
