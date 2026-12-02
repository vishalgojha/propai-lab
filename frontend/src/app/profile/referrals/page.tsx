"use client";

export const dynamic = "force-dynamic";

import ReferralPanel from "@/components/ReferralPanel";

export default function ReferralsPage() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-8">
      <h1 className="mb-4 text-xl font-bold text-white">Referrals</h1>
      <ReferralPanel />
    </div>
  );
}
