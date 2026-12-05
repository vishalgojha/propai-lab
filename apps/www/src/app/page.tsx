import Link from "next/link";
import { ArrowRight, KeyRound, MessageSquare, Search, ShieldCheck } from "lucide-react";
import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import { NoPhotosFaqJsonLd } from "@/components/NoPhotosFaq";
import { getPublicMapListings } from "@/lib/natural-search";
import { isStopwordPlace, toListingCardViewModel } from "@/lib/listing-card";
import { ShortlistProvider } from "@/components/ShortlistProvider";
import ListingTile from "@/components/ListingTile";

export const revalidate = 300;
export const dynamic = "force-dynamic";

const CLIENT_INSTINCT_MESSAGE =
  "I am a PropAI buyer or tenant, not a broker. Help me find a property in Mumbai. Use PropAI's public REST API. First read https://api.propai.live/api/public/v1/docs, then search only the public shared-market listings. Never ask me for broker credentials, private WhatsApp data, source phone numbers, or workspace access. Open the public listing URL when I want to contact a broker.";

export const metadata = {
  title: "PropAI: Find Mumbai flats for rent and sale, fresh from brokers",
  description:
    "Search recent Mumbai flats and commercial spaces for rent or sale. Browse by locality, see how fresh each listing is, or ask a chat assistant to find a place for you.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "PropAI: Find Mumbai flats for rent and sale, fresh from brokers",
    description:
      "Recent Mumbai listings you can browse by locality or ask an assistant to search for you.",
    type: "website",
  },
  robots: { index: true, follow: true },
};

const capabilities = [
  {
    Icon: Search,
    title: "Search Mumbai listings",
    body: "Filter by locality, BHK, budget, furnishing, and rent or sale. Listings come from posts Mumbai brokers share with each other, not old portal uploads.",
  },
  {
    Icon: ShieldCheck,
    title: "See how fresh a listing is",
    body: "Every listing shows when it was first and last seen, and it drops off after 30 quiet days. You know if a place is likely still available.",
  },
  {
    Icon: MessageSquare,
    title: "Chat to find a place",
    body: "Prefer chatting? Tell the PropAI assistant on WhatsApp what you want, for example a 2 BHK in Bandra under 1.5 crore, and it finds matching listings for you.",
  },
];

export default async function WWWPage() {
  let latest: Awaited<ReturnType<typeof getPublicMapListings>> = [];
  try {
    const pool = await getPublicMapListings(60);
    latest = pool
      .filter((row) => row.micro_market && !isStopwordPlace(row.building_name))
      .slice(0, 9);
  } catch {
    latest = [];
  }
  return (
    <div className="www-shell min-h-screen text-white">
      <SiteHeader />
      <NoPhotosFaqJsonLd />
      <main id="main-content">
        <section className="home-hero mp-container px-4 lg:px-6 pt-12 lg:pt-20 pb-10 max-w-5xl mx-auto">
          <div className="home-hero-grid">
            <div>
              <p className="mp-eyebrow"><span /> Mumbai flats and commercial spaces</p>
              <h1 className="text-[34px] lg:text-[54px] leading-[1.05] font-bold max-w-3xl">
                Find your next place in Mumbai, <em className="text-green-400 not-italic">fresh from brokers</em>.
              </h1>
              <p className="mt-5 max-w-2xl text-[15px] lg:text-[17px] text-zinc-400 leading-relaxed">
                Browse recent flats and commercial spaces for rent or sale. See how fresh each listing is, explore
                localities, or just tell our chat assistant what you are looking for.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Link href="/map" className="site-primary-cta">
                  Browse listings <ArrowRight className="inline h-4 w-4" aria-hidden="true" />
                </Link>
                <a
                  href={`https://wa.me/16508702892?text=${encodeURIComponent(CLIENT_INSTINCT_MESSAGE)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="site-login-link"
                >
                  Chat on WhatsApp
                </a>
                <Link href="/localities" className="site-login-link">
                  Browse localities
                </Link>
                <Link href="/search" className="site-login-link">
                  Search by words
                </Link>
              </div>
            </div>
            <div className="home-signal-panel" aria-label="How PropAI works">
              <div className="home-signal-topline"><span /> HOW IT WORKS</div>
              <div className="home-signal-line"><Search aria-hidden="true" /><span>Tell us what you want, like a 2 BHK in Bandra</span></div>
              <div className="home-signal-line"><ShieldCheck aria-hidden="true" /><span>See how recent each listing is</span></div>
              <div className="home-signal-line"><MessageSquare aria-hidden="true" /><span>Open the listing for details</span></div>
              <div className="home-signal-footer">No sign-up needed to look around.</div>
            </div>
          </div>
        </section>

        {latest.length > 0 && (
          <section id="latest" className="mp-container px-4 lg:px-6 py-10 max-w-5xl mx-auto scroll-mt-24">
            <div className="flex items-end justify-between gap-4">
              <h2 className="text-2xl lg:text-3xl font-semibold">Latest listings</h2>
              <Link href="/map" className="site-login-link whitespace-nowrap">See all <ArrowRight className="inline h-4 w-4" aria-hidden="true" /></Link>
            </div>
            <ShortlistProvider>
              <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {latest.map((row) => (
                  <ListingTile key={row.id} card={toListingCardViewModel(row, false)} buildingName={row.building_name} footerNote="Recent listing" />
                ))}
              </div>
            </ShortlistProvider>
          </section>
        )}

        <section className="mp-container px-4 lg:px-6 py-10 max-w-5xl mx-auto">
          <h2 className="text-2xl lg:text-3xl font-semibold">What you can do on PropAI</h2>
          <div className="mt-6 grid gap-5 md:grid-cols-3">
            {capabilities.map(({ Icon, title, body }) => (
              <div key={title} className="rounded-2xl border border-white/10 bg-zinc-950/60 p-5">
                <Icon className="h-5 w-5 text-green-300" aria-hidden="true" />
                <h3 className="mt-3 text-base font-semibold">{title}</h3>
                <p className="mt-2 text-sm text-zinc-400 leading-relaxed">{body}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mp-container px-4 lg:px-6 py-10 max-w-5xl mx-auto">
          <div className="rounded-2xl border border-white/10 bg-zinc-950/60 p-6 flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <div className="flex items-start gap-3">
              <KeyRound className="h-5 w-5 text-green-300 mt-0.5" aria-hidden="true" />
              <div>
                <h2 className="text-lg font-semibold">Are you a broker?</h2>
                <p className="mt-1 text-sm text-zinc-400 leading-relaxed">
                  Manage your own listings, clients and WhatsApp groups in your PropAI workspace at app.propai.live.
                </p>
              </div>
            </div>
            <a href="https://app.propai.live/auth/login" className="site-login-link whitespace-nowrap">
              Broker login <ArrowRight className="inline h-4 w-4" aria-hidden="true" />
            </a>
          </div>
        </section>
        <section id="developers" className="mp-container px-4 lg:px-6 py-10 max-w-5xl mx-auto scroll-mt-24">
          <details className="rounded-2xl border border-white/10 bg-zinc-950/60 p-6">
            <summary className="cursor-pointer text-lg font-semibold">For developers</summary>
            <p className="mt-3 text-sm text-zinc-400 leading-relaxed">
              Public listings are available read-only to your own AI tools. No key is needed, and nothing private is exposed.
            </p>
            <p className="mt-3 text-xs text-zinc-500">MCP connector URL:</p>
            <code className="mt-1 block rounded-lg border border-white/10 bg-black/40 px-3 py-2 font-mono text-xs sm:text-sm text-green-300 break-all select-all">https://mcp.propai.live/mcp</code>
            <p className="mt-3 text-xs text-zinc-500">REST API guide:</p>
            <code className="mt-1 block rounded-lg border border-white/10 bg-black/40 px-3 py-2 font-mono text-xs sm:text-sm text-green-300 break-all select-all">https://api.propai.live/api/public/v1/docs</code>
          </details>
        </section>
      </main>
      <SiteFooter />
    </div>
  );
}
