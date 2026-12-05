import type { MetadataRoute } from "next";
import { getSiteUrl } from "@/lib/site";
import { getPublishedBlogPosts } from "@/lib/blog";
import { getServerSupabase } from "@/lib/supabase";
import { cleanBuildingName } from "@/lib/localities";
import { buildListingSlug } from "@/lib/listing-card";

// Sitemap contents come from live Supabase inventory, but do not rebuild on
// every crawler request. A one-hour sitemap snapshot is appropriate because
// the sitemap itself is a crawl hint, not the live inventory surface.
export const revalidate = 3600;
// Keep database-backed sitemap generation out of the image build, where the
// production Supabase credentials are intentionally unavailable. The input
// datasets above are independently cached at request time.
export const dynamic = "force-dynamic";


export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  // Static pages, blog posts and gated public listings.
  const baseUrl = getSiteUrl();
  const now = new Date();
  const urls: MetadataRoute.Sitemap = [
    { url: baseUrl, lastModified: now, changeFrequency: "daily", priority: 1 },
    { url: `${baseUrl}/about`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    { url: `${baseUrl}/localities`, lastModified: now, changeFrequency: "daily", priority: 0.8 },
    { url: `${baseUrl}/blog`, lastModified: now, changeFrequency: "weekly", priority: 0.7 },
  ];
  const blogPosts = await getPublishedBlogPosts(5000);
  for (const post of blogPosts) {
    urls.push({
      url: `${baseUrl}/blog/${post.slug}`,
      lastModified: new Date(post.updated_at || post.published_at),
      changeFrequency: "monthly",
      priority: 0.6,
    });
  }
  // Public listings come from listings_unified_public, which already applies
  // the publication gate and nulls broker identity. Capped well under the
  // 50k sitemap limit.
  const supabase = getServerSupabase();
  if (supabase) {
    try {
      const { data } = await supabase
        .from("listings_unified_public")
        .select("id,bhk,micro_market,building_name,property_type,intent,summary_title,last_seen")
        .order("last_seen", { ascending: false })
        .limit(20000);
      for (const row of data ?? []) {
        const slug = buildListingSlug({
          id: row.id,
          bhk: row.bhk,
          micro_market: row.micro_market,
          building_name: cleanBuildingName(row.building_name),
          property_type: row.property_type,
          intent: row.intent,
          title: row.summary_title,
        });
        if (!slug || !row.id) continue;
        urls.push({
          url: `${baseUrl}/listings/${slug}/${row.id}`,
          lastModified: row.last_seen ? new Date(row.last_seen) : now,
          changeFrequency: "weekly",
          priority: 0.55,
        });
      }
    } catch {
      // Listing URLs are a crawl hint; fall back to static pages.
    }
  }
  return urls;
}
