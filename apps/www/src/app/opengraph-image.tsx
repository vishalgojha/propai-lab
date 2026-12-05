import { ImageResponse } from "next/og";

export const runtime = "edge";
export const alt = "PropAI — Real listings from broker WhatsApp groups";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          backgroundColor: "#12211A",
          padding: "80px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 20, marginBottom: 40 }}>
          <svg width="64" height="64" viewBox="0 0 64 64" fill="none">
            <rect width="64" height="64" rx="16" fill="#090d12" />
            <path d="M37 6L18 35h13L27 58l19-29H33L37 6Z" fill="#3EE88A" />
          </svg>
          <div style={{ display: "flex", fontSize: 52, fontWeight: 700, color: "#F3EEE1" }}>
            Prop<span style={{ color: "#3EE88A" }}>AI</span>
          </div>
        </div>
        <div style={{ display: "flex", fontSize: 68, fontWeight: 700, color: "#F3EEE1", lineHeight: 1.1 }}>
          Mumbai&apos;s freshest property
        </div>
        <div style={{ display: "flex", fontSize: 68, fontWeight: 700, color: "#3EE88A", lineHeight: 1.1 }}>
          listings, straight from brokers
        </div>
        <div style={{ display: "flex", fontSize: 30, color: "#A5B5A9", marginTop: 28 }}>
          Real inventory from WhatsApp broker networks — no stale photos.
        </div>
      </div>
    ),
    { ...size },
  );
}
