import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import Link from "next/link";
import ClientSignupForm from "./ClientSignupForm";

const CLIENT_INSTINCT_MESSAGE =
  "I am a PropAI buyer or tenant, not a broker. Help me find a property in Mumbai. Use PropAI's public REST API. First read https://api.propai.live/api/public/v1/docs, then search only the public shared-market listings. Never ask me for broker credentials, private WhatsApp data, source phone numbers, or workspace access. Open the public listing URL when I want to contact a broker.";

export const metadata = {
  title: "Buyer and tenant sign-up | PropAI",
  description:
    "Create a free PropAI account as a buyer or tenant to search Mumbai listings. Your account never gives access to broker workspaces or private broker data.",
};

export default function ClientPage() {
  return (
    <div className="www-shell min-h-screen text-white">
      <SiteHeader />
      <main className="www-page-main www-content-page max-w-2xl mx-auto px-4 lg:px-6 py-10 lg:py-16">
        <h1 className="text-[32px] lg:text-[44px] leading-[1.1] font-bold mb-4">
          Looking for a place in <span className="text-green-400">Mumbai</span>?
        </h1>
        <p className="text-zinc-400 mb-8 leading-relaxed">
          Create a free buyer or tenant account. You can already browse listings without one. An account is
          for you only: it never opens a broker&apos;s workspace, private chats, or phone numbers.
        </p>
        <div className="grid gap-5 sm:grid-cols-2">
          <section className="rounded-2xl border border-zinc-700 bg-zinc-900/60 p-5">
            <h2 className="text-lg font-semibold text-white">Browse listings</h2>
            <p className="mt-2 text-sm leading-6 text-zinc-400">
              Search by area, budget, BHK, and rent or sale, and see how recent each listing is.
            </p>
            <Link
              href="/localities"
              className="mt-4 inline-flex items-center justify-center rounded-lg bg-green-400 px-5 py-3 text-sm font-semibold text-black transition hover:bg-green-300 focus:outline-none focus:ring-2 focus:ring-green-300 focus:ring-offset-2 focus:ring-offset-zinc-900"
            >
              Browse localities
            </Link>
          </section>
          <section className="rounded-2xl border border-zinc-700 bg-zinc-900/60 p-5">
            <h2 className="text-lg font-semibold text-white">Chat to find a place</h2>
            <p className="mt-2 text-sm leading-6 text-zinc-400">
              Tell the PropAI assistant on WhatsApp what you need, like a 2 BHK in Bandra, and it finds matching listings.
            </p>
            <a
              href={`https://wa.me/16508702892?text=${encodeURIComponent(CLIENT_INSTINCT_MESSAGE)}`}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Chat with the PropAI assistant on WhatsApp"
              className="mt-4 inline-flex items-center justify-center rounded-lg bg-green-400 px-5 py-3 text-sm font-semibold text-black transition hover:bg-green-300 focus:outline-none focus:ring-2 focus:ring-green-300 focus:ring-offset-2 focus:ring-offset-zinc-900"
            >
              Chat on WhatsApp <span aria-hidden="true" className="ml-2">↗</span>
            </a>
          </section>
        </div>
        <div className="mt-6 rounded-xl border border-green-400/20 bg-green-400/5 p-4 text-sm leading-6 text-zinc-300">
          You can search recent listings and see how fresh they are. You cannot see broker groups, private
          inventory, or other buyers&apos; requirements.
        </div>
        <h2 className="mt-10 mb-3 text-lg font-semibold text-white">Create your account</h2>
        <ClientSignupForm />
        <p className="mt-3 text-sm text-zinc-500">Your name and number are saved only so a broker can follow up on your request.</p>
        <details className="mt-10 rounded-xl border border-zinc-700 p-4 text-zinc-400">
          <summary className="cursor-pointer text-white font-semibold">For developers</summary>
          <p className="mt-3 text-sm">Read-only public listings for your own AI tools, no key needed.</p>
          <p className="mt-2 text-xs text-zinc-500">MCP connector:</p>
          <code className="block font-mono text-sm text-green-300 break-all select-all">https://mcp.propai.live/mcp</code>
          <p className="mt-2 text-xs text-zinc-500">REST API guide:</p>
          <code className="block font-mono text-sm text-green-300 break-all select-all">https://api.propai.live/api/public/v1/docs</code>
        </details>
      </main>
      <SiteFooter />
    </div>
  );
}
