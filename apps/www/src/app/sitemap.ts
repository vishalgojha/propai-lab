import type { MetadataRoute } from "next";
import { getSiteUrl } from "@/lib/site";
import { getPublishedBlogPosts } from "@/lib/blog";

// Sitemap contents come from live Supabase inventory, but do not rebuild on
// every crawler request. A one-hour sitemap snapshot is appropriate because
// the sitemap itself is a crawl hint, not the live inventory surface.
export const revalidate = 3600;
// Keep database-backed sitemap generation out of the image build, where the
// production Supabase credentials are intentionally unavailable. The input
// datasets above are independently cached at request time.
export const dynamic = "force-dynamic";


export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  // Non-listing public pages only. Locality detail, building, project and
  // listing URLs are deliberately excluded while they stay noindex.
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
  return urls;
}
