import type { Metadata } from "next";
import BrokerLandingClient from "./BrokerLandingClient";

export const metadata: Metadata = {
  title: "Searchable WhatsApp deal flow for brokers | PropAI",
  description:
    "PropAI lets Indian real-estate brokers search the WhatsApp group messages they choose to connect, through Instinct, Claude or any MCP assistant, and keep leads and deals in one private workspace.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "Searchable WhatsApp deal flow for brokers | PropAI",
    description:
      "Connect your chosen WhatsApp property groups and search them in plain English through Instinct or Claude.",
    type: "website",
  },
  robots: { index: true, follow: true },
};

export default function BrokerLandingPage() {
  return <BrokerLandingClient />;
}
