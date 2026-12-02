"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Check, ClipboardList, Network, Search, Sparkles, Users, Zap } from "lucide-react";
import BrokerSignature from "@/components/BrokerSignature";
import BrokerAccessPanel from "@/components/BrokerAccessPanel";

const steps = [
  ["01", "Capture", "Bring your selected WhatsApp conversations into one operating inbox."],
  ["02", "Ask", "Ask Instinct or Claude in plain English. It searches the messages from your connected groups."],
  ["03", "Find", "Look up listings and buyer requirements by locality, building, BHK, budget and more, without scrolling chats."],
  ["04", "Match", "Check which of your listings fit a buyer requirement, with the original message to verify."],
  ["05", "Follow up", "Draft replies and track leads and deals in your workspace. You send every message yourself."],
] as const;

const capabilities = [
  [Network, "WhatsApp Inbox", "Your private view of the messages captured from the WhatsApp groups you chose."],
  [Search, "Search & Match", "Search by locality, building, BHK, budget, sale or rent, and more."],
  [Users, "Leads & Clients", "Keep buyer context, requirements, conversations, and next actions together."],
  [ClipboardList, "Inventory & Deals", "Track your stock, shortlist candidates, deal status, viewings, and follow-ups."],
  [Sparkles, "Ads Studio", "Draft ad copy from the property details you give it. Publishing needs your approval."],
  [Zap, "Brokerage Intelligence", "A dashboard that shows what needs attention in your workspace."],
] as const;

export default function BrokerLandingClient() {
  const [accessOpen, setAccessOpen] = useState(false);
  const [accessMode, setAccessMode] = useState<"signin" | "signup">("signup");
  const [accessNext, setAccessNext] = useState("/inbox");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("access") !== "signin") return;
    const next = params.get("next");
    if (next && next.startsWith("/") && !next.startsWith("//")) setAccessNext(next);
    setAccessMode("signin");
    setAccessOpen(true);
  }, []);

  function openAccess(mode: "signin" | "signup") {
    setAccessMode(mode);
    setAccessOpen(true);
  }


  return (
    <main className="broker-landing min-h-screen overflow-hidden">
      <header className="broker-nav"><div className="broker-container flex h-20 items-center justify-between"><Link href="/" className="flex items-center gap-3" aria-label="PropAI home"><img src="/propai-logo.svg" alt="" aria-hidden="true" className="h-8 w-8" /><span className="text-lg font-semibold">PropAI</span></Link><nav className="hidden items-center gap-8 text-sm text-[var(--text-secondary)] md:flex"><a href="#how-it-works">How it works</a><a href="#capabilities">Capabilities</a><a href="#pricing">Pricing</a></nav><div className="flex items-center gap-5"><button type="button" onClick={() => openAccess("signin")} className="hidden text-sm text-[var(--text-secondary)] hover:text-[var(--foreground)] sm:inline">Sign in</button><button type="button" onClick={() => openAccess("signup")} className="broker-button">Start using PropAI</button></div></div></header>

      <section className="broker-hero"><div className="broker-container grid items-center gap-14 lg:grid-cols-[1fr_0.86fr] lg:gap-20"><div><p className="broker-kicker">Your private brokerage copilot</p><h1>Connect Instinct to the <em>WhatsApp market you already use.</em></h1><p className="broker-hero-copy">PropAI lets Instinct search the WhatsApp group messages you choose to connect, in a workspace that is separate from other brokerages. No Instinct? Connect Claude or any MCP client instead.</p><div className="mt-8 flex flex-wrap items-center gap-5"><button type="button" onClick={() => openAccess("signup")} className="broker-button broker-button-large">Start using PropAI <ArrowRight className="h-4 w-4" /></button><a href="#how-it-works" className="broker-text-link">See how it works <span aria-hidden="true">↓</span></a></div><div className="broker-proof"><span><Check className="h-3.5 w-3.5" /> Private workspace tools</span><span><Check className="h-3.5 w-3.5" /> PropAI never sends messages for you</span></div></div><BrokerSignature /></div></section>


      <section className="broker-video-section" aria-labelledby="mcp-video-title"><div className="broker-container broker-video-layout"><div><p className="broker-kicker">See it in 30 seconds</p><h2 id="mcp-video-title">No Instinct? Connect Claude or any MCP client.</h2><p className="broker-section-copy">Copy one URL, approve access, and ask questions about your own WhatsApp group messages in plain English.</p><a href="#pricing" className="broker-text-link">Choose your plan <span aria-hidden="true">↓</span></a></div><div className="broker-video-card"><video controls preload="metadata" playsInline className="broker-video" aria-label="How to connect PropAI MCP to Claude"><source src="/videos/propai-mcp-tutorial.mp4" type="video/mp4" />Your browser does not support the PropAI MCP tutorial video.</video><p className="broker-video-note">Private workspace · You send every message yourself</p></div></div></section>

      <section className="broker-section broker-divider"><div className="broker-container"><div className="mb-14 max-w-2xl"><p className="broker-kicker">From WhatsApp noise to a working market</p><h2>From a busy WhatsApp group to something you can search.</h2></div><div id="how-it-works" className="broker-pipeline">{steps.map(([number, title, description]) => <article key={number} className="broker-step"><div className="broker-step-number">{number}</div><h3>{title}</h3><p>{description}</p></article>)}</div></div></section>

      <section id="capabilities" className="broker-section broker-section-muted"><div className="broker-container"><div className="mb-12 max-w-2xl"><p className="broker-kicker">The Brokerage OS</p><h2>One private workspace for the work between message and closing.</h2><p className="broker-section-copy">Capture, search, match, follow up, and track deals, with the original messages available to check.</p></div><div className="broker-capability-grid">{capabilities.map(([Icon, title, description]) => <article key={title} className="broker-capability"><Icon className="h-5 w-5 text-[var(--accent)]" /><h3>{title}</h3><p>{description}</p></article>)}</div></div></section>

      <section id="pricing" className="broker-section broker-divider"><div className="broker-container"><div className="mb-12 max-w-2xl"><p className="broker-kicker">One PropAI, priced by how many numbers you connect</p><h2>Use PropAI through Instinct or any MCP assistant.</h2><p className="broker-section-copy">Every plan keeps your brokerage workspace private and includes the same PropAI. The only difference is how many WhatsApp numbers feed one account.</p></div><div className="broker-pricing-grid"><article className="broker-price-card"><div className="flex items-start justify-between gap-4"><div><p className="broker-mono-label">SOLO</p><h3 className="mt-3 text-xl">Solo</h3></div><Network className="h-5 w-5 text-[var(--accent)]" /></div><div className="broker-price">₹799 <span>/ month</span></div><p>One WhatsApp number in your private PropAI workspace, used through Instinct, Claude, or another MCP assistant. Your assistant&apos;s own subscription is separate.</p><ul className="broker-plan-list"><li><Check className="h-4 w-4" /> Search your private captured messages</li><li><Check className="h-4 w-4" /> Match, summarize, and draft ads and replies</li><li><Check className="h-4 w-4" /> 1 WhatsApp number in one account</li></ul><button type="button" onClick={() => openAccess("signup")} className="broker-button broker-button-large mt-6 w-full">Choose Solo <ArrowRight className="h-4 w-4" /></button></article><article className="broker-price-card"><div className="flex items-start justify-between gap-4"><div><p className="broker-mono-label">2 NUMBERS</p><h3 className="mt-3 text-xl">2 Numbers</h3></div><Network className="h-5 w-5 text-[var(--accent)]" /></div><div className="broker-price">₹999 <span>/ month</span></div><p>Everything in Solo, with two WhatsApp numbers connected to the same account.</p><ul className="broker-plan-list"><li><Check className="h-4 w-4" /> Everything in Solo</li><li><Check className="h-4 w-4" /> 2 WhatsApp numbers in one account</li><li><Check className="h-4 w-4" /> One workspace, one bill</li></ul><button type="button" onClick={() => openAccess("signup")} className="broker-button broker-button-large mt-6 w-full">Choose 2 Numbers <ArrowRight className="h-4 w-4" /></button></article><article className="broker-price-card"><div className="flex items-start justify-between gap-4"><div><p className="broker-mono-label">3 NUMBERS</p><h3 className="mt-3 text-xl">3 Numbers</h3></div><Network className="h-5 w-5 text-[var(--accent)]" /></div><div className="broker-price">₹1,299 <span>/ month</span></div><p>Everything in Solo, with three WhatsApp numbers connected to the same account.</p><ul className="broker-plan-list"><li><Check className="h-4 w-4" /> Everything in Solo</li><li><Check className="h-4 w-4" /> 3 WhatsApp numbers in one account</li><li><Check className="h-4 w-4" /> One workspace, one bill</li></ul><button type="button" onClick={() => openAccess("signup")} className="broker-button broker-button-large mt-6 w-full">Choose 3 Numbers <ArrowRight className="h-4 w-4" /></button></article></div></div></section>

      <section className="broker-cta"><div className="broker-container text-center"><p className="broker-kicker">The question to ask every morning</p><h2>What would you have missed today?</h2><p>The property you need may already have been posted somewhere in your connected network. PropAI helps you find the market being generated by real broker conversations — before it disappears into the scroll.</p><button type="button" onClick={() => openAccess("signup")} className="broker-button broker-button-light">Make your market searchable <ArrowRight className="h-4 w-4" /></button></div></section>

      <footer className="broker-footer"><div className="broker-container flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"><span>PropAI Broker OS</span><span>Your WhatsApp property network, organised for business.</span><span>PropAI was founded by Vishal Ojha, a Mumbai realtor. <a href="https://www.linkedin.com/in/ojhavishal" target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">Vishal Ojha on LinkedIn</a></span></div></footer>
      {accessOpen && <BrokerAccessPanel nextPath={accessNext} initialMode={accessMode} onClose={() => setAccessOpen(false)} />}
    </main>
  );
}
