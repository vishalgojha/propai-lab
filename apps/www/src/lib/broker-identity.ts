// Broker identity switch. Default is HIDDEN: no broker name, id, phone or
// contact redirect is shown on public pages, JSON-LD or public APIs.
// Showing identity needs an explicit env opt-in (PUBLIC_SHOW_BROKER_IDENTITY=1),
// which is only for the owner's chosen "option 1" and is never the default.
export function hideBrokerIdentity(): boolean {
  return process.env.PUBLIC_SHOW_BROKER_IDENTITY !== "1";
}

// Anonymous contact redirect is OFF unless explicitly enabled.
export function publicContactEnabled(): boolean {
  return process.env.PUBLIC_CONTACT_ENABLED === "1" && !hideBrokerIdentity();
}
