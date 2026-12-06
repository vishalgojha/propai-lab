import { searchNaturalLanguageListings } from "@/lib/natural-search";
import { getAllLocalities } from "@/lib/localities";
import SiteHeader from "@/components/SiteHeader";
import SiteFooter from "@/components/SiteFooter";
import { ShortlistProvider } from "@/components/ShortlistProvider";
import ShortlistBar from "@/components/ShortlistBar";
import SearchResultsView from "@/components/SearchResultsView";
import { NOINDEX } from "@/lib/seo";

const GOOGLE_MAPS_API_KEY =
  process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY ||
  process.env.GOOGLE_MAPS_API_KEY ||
  null;

export const revalidate = 300;
export const dynamic = "force-dynamic";

export const metadata = {
  title: "Search Listings — PropAI",
  description:
    "Search recent Mumbai flats and commercial spaces by area, budget and BHK, or chat with the PropAI assistant on WhatsApp.",
  robots: NOINDEX,
  alternates: {
    canonical: "/search",
  },
};

type SearchParams = Promise<{ q?: string; asset?: string; page?: string }>;

async function getSearchLocalities() {
  try {
    return await Promise.race([
      getAllLocalities(),
      new Promise<Awaited<ReturnType<typeof getAllLocalities>>>((_, reject) =>
        setTimeout(() => reject(new Error("Locality lookup timed out")), 8000),
      ),
    ]);
  } catch (err) {
    console.error("getAllLocalities failed:", err);
    return [] as Awaited<ReturnType<typeof getAllLocalities>>;
  }
}

function HowToSearchPanel() {
  return (
    <form action="/search" method="get" className="flex flex-col gap-3 sm:flex-row">
      <input
        name="q"
        type="search"
        placeholder="2 BHK for rent in Bandra West"
        className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-[var(--text-primary)]"
        aria-label="Describe the property you want"
      />
      <button type="submit" className="rounded-lg bg-green-400 px-5 py-3 font-semibold text-black">Search</button>
    </form>
  );
}

export default async function SearchPage({ searchParams }: { searchParams: SearchParams }) {
  const { q = "", asset: assetParam = "", page: pageParam = "" } = await searchParams;
  const query = q.trim();
  // Result pages are slices of one ranked candidate set (capped upstream at
  // 300), so page depth is limited to what that set can fill.
  const page = Math.max(0, Math.min(11, Number.parseInt(pageParam, 10) || 0));
  const PAGE_SIZE = 24;
  const asset =
    assetParam === "residential" || assetParam === "commercial" ? assetParam : null;

  let state: Awaited<ReturnType<typeof searchNaturalLanguageListings>> | null = null;
  let searchError = false;
  if (query) {
    const knownLocalities = await getSearchLocalities();
    try {
      // One extra row beyond the page window tells us a next page exists;
    // the ranking API only ever returns up to the requested limit.
    state = await searchNaturalLanguageListings(query, (page + 1) * PAGE_SIZE + 1, asset, knownLocalities);
    } catch (err) {
      console.error("searchNaturalLanguageListings failed:", err);
      searchError = true;
    }
  }

  const pageResults = state ? state.results.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE) : [];
  const totalFetched = state ? state.results.length : 0;
  const hasListingResults = pageResults.length > 0;
  const assetQS = asset ? `&asset=${asset}` : "";
  const baseQS = `/search?q=${encodeURIComponent(query)}${assetQS}`;

  return (
    <div className="www-shell min-h-screen">
      <SiteHeader />
      <ShortlistProvider>
        <main className="www-page-main www-search-page mx-auto max-w-[1600px] px-4 py-6 sm:px-8 lg:py-12 xl:px-12">
          <header className="max-w-4xl">
            <h1 className="text-[28px] font-bold leading-[1.08] text-[var(--text-primary)] sm:text-[34px] lg:text-[48px]">
              Search Mumbai listings
            </h1>
            <p className="mt-4 max-w-3xl text-[15px] text-[var(--text-secondary)] lg:text-[18px]">
              Type what you want, like &ldquo;2 BHK in Bandra West under 1.5 crore&rdquo;, or chat with the PropAI assistant on WhatsApp.
            </p>
            <div className="mt-8">
              <HowToSearchPanel />
            </div>
          </header>

          {query ? (
            <section className="mt-10 space-y-6">
              {searchError ? (
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 lg:p-8">
                  <h2 className="text-lg font-semibold text-[var(--text-primary)]">No matching listings right now</h2>
                  <p className="mt-2 text-sm text-[var(--text-secondary)]">
                    We couldn&apos;t load results for this search right now. Searches can currently return no results.
                  </p>
                </div>
              ) : hasListingResults && state ? (
                <>
                  <p className="text-sm text-[var(--text-secondary)]">
                    Showing {page * PAGE_SIZE + 1} to {page * PAGE_SIZE + pageResults.length} listings
                  </p>
                  <SearchResultsView results={pageResults} googleMapsApiKey={GOOGLE_MAPS_API_KEY} />
                  <nav className="flex items-center justify-between" aria-label="Result pages">
                    {page > 0 ? (
                      <a href={`${baseQS}&page=${page - 1}`} className="rounded-lg border border-[var(--border-subtle)] px-4 py-2 text-sm font-semibold text-[var(--text-primary)]">&larr; Previous</a>
                    ) : <span />}
                    {totalFetched > page * PAGE_SIZE + pageResults.length ? (
                      <a href={`${baseQS}&page=${page + 1}`} className="rounded-lg bg-green-400 px-4 py-2 text-sm font-semibold text-black">Next &rarr;</a>
                    ) : <span />}
                  </nav>
                </>
              ) : (
                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 lg:p-8">
                  <h2 className="text-lg font-semibold text-[var(--text-primary)]">No matching listings right now</h2>
                  <p className="mt-2 text-sm text-[var(--text-secondary)]">
                    Searches can currently return no results. Matching listings, when available, can be returned as links
                    without broker phone numbers.
                  </p>
                </div>
              )}
            </section>
          ) : null}
        </main>
        <ShortlistBar />
      </ShortlistProvider>
      <SiteFooter />
    </div>
  );
}
