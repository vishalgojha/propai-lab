import type { MetadataRoute } from "next";

// Public non-listing pages are crawlable. API routes (including the
// contact-broker redirect) are never crawlable. Listing, building and
// locality-detail pages stay noindex via page metadata until the broker
// identity and consent decision is made.
export default function robots(): MetadataRoute.Robots {
  const base = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.propai.live").replace(/\/$/, "");
  return {
    rules: { userAgent: "*", allow: "/", disallow: ["/api/", "/client", "/search"] },
    sitemap: `${base}/sitemap.xml`,
  };
}
