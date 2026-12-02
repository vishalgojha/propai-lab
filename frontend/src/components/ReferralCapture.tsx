"use client";

import { useEffect } from "react";

export const REFERRAL_STORAGE_KEY = "propai_ref";

// Saves ?ref=CODE from a referral link so it survives until sign-up.
export default function ReferralCapture() {
  useEffect(() => {
    try {
      const code = new URLSearchParams(window.location.search).get("ref")?.trim().toUpperCase() || "";
      if (/^[A-Z0-9]{6,12}$/.test(code)) window.localStorage.setItem(REFERRAL_STORAGE_KEY, code);
    } catch {
      /* storage blocked: referral simply not captured */
    }
  }, []);
  return null;
}
