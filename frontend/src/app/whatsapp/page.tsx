"use client";

import { useSearchParams } from "next/navigation";
import { GroupedTabs } from "@/components/GroupedTabs";
import { ConnectionCenterPage } from "../connections/page";

const tabs = [
  { id: "numbers", label: "My Numbers" },
  { id: "groups", label: "Groups" },
];

export default function WhatsAppPage() {
  const params = useSearchParams();
  const active = tabs.some((tab) => tab.id === params.get("tab")) ? params.get("tab")! : "numbers";
  return <main className={`propai-whatsapp-page mx-auto w-full px-4 pb-24 pt-10 lg:px-7 ${active === "groups" ? "max-w-none" : "max-w-7xl"}`}><h1 className="mb-6 text-3xl font-semibold text-[var(--zone-light-text-primary)]">WhatsApp</h1><GroupedTabs tabs={tabs} active={active} /><ConnectionCenterPage view={active === "groups" ? "groups" : "numbers"} /></main>;
}
