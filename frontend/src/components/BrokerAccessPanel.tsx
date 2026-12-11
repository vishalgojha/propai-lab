"use client";

import { useState } from "react";
import { AlertCircle, ArrowRight, CheckCircle, Eye, EyeOff, Loader2, Lock, Mail, User, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { INSTINCT_SIGNUP_PROMPT, INSTINCT_SIGNUP_WHATSAPP_URL } from "@/lib/instinctHandoff";
import { sendPasswordReset, signInWithEmail, signInWithMagicLink, signUp } from "@/lib/auth";

type AccessMode = "signin" | "signup";

function normalizeIndianMobile(value: string): string {
  const digits = value.replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) return digits.slice(-10);
  if (digits.length === 11 && digits.startsWith("0")) return digits.slice(-10);
  return digits;
}

function formatIndianMobile(value: string): string {
  const digits = normalizeIndianMobile(value);
  return /^[6-9]\d{9}$/.test(digits)
    ? `+91 ${digits.slice(0, 5)} ${digits.slice(5)}`
    : value;
}

// The short assistant-connection code (not a secret). Carried in the account's
// signup metadata so confirming the email on another device still returns to it.
function connectCodeFromNext(nextPath?: string): string | undefined {
  const m = /^\/connect\?code=([A-Za-z0-9-]{4,32})$/.exec(nextPath || "");
  return m ? m[1].toUpperCase() : undefined;
}

export default function BrokerAccessPanel({ onClose, nextPath = "/inbox", initialMode = "signin" }: { onClose: () => void; nextPath?: string; initialMode?: AccessMode }) {
  const router = useRouter();
  const [mode, setMode] = useState<AccessMode>(initialMode);
  const [promptCopied, setPromptCopied] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [phone, setPhone] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const [accountCreated, setAccountCreated] = useState(false);

  function switchMode(nextMode: AccessMode) {
    setMode(nextMode);
    setAccountCreated(false);
    setMessage(null);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setMessage(null);
    setLoading(true);

    try {
      if (mode === "signin") {
        await signInWithEmail(email.trim(), password);
        try { window.localStorage.setItem("propai_post_signin", String(Date.now())); } catch { /* optional */ }
        router.push(nextPath);
        router.refresh();
        return;
      }

      const phoneDigits = normalizeIndianMobile(phone);
      if (password.length < 8) throw new Error("Use at least 8 characters for your password.");
      if (!/^[6-9]\d{9}$/.test(phoneDigits)) throw new Error("Enter a valid 10-digit Indian WhatsApp/mobile number.");

      // New workspaces land on the WhatsApp connection step after email confirmation,
      // unless they came from an assistant connection link: then return to it.
      window.localStorage.setItem(
        "propai_auth_next",
        nextPath && nextPath.startsWith("/connect?code=") ? nextPath : "/whatsapp?tab=numbers",
      );
      await signUp(
        email.trim(),
        password,
        `${window.location.origin}/auth/callback`,
        fullName.trim(),
        workspaceName.trim() || undefined,
        `+91${phoneDigits}`,
        connectCodeFromNext(nextPath),
      );
      setAccountCreated(true);
      setMessage({ kind: "success", text: "Check your email to confirm your PropAI workspace." });
    } catch (error: unknown) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "We could not complete that request." });
    } finally {
      setLoading(false);
    }
  }

  async function sendMagicLink() {
    if (!email.trim()) {
      setMessage({ kind: "error", text: "Enter your email first." });
      return;
    }
    setLoading(true);
    setMessage(null);
    try {
      await signInWithMagicLink(email.trim(), `${window.location.origin}/auth/callback`);
      setMessage({ kind: "success", text: "Magic link sent. Check your email to continue." });
    } catch (error: unknown) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "We could not send the magic link." });
    } finally {
      setLoading(false);
    }
  }

  async function sendResetLink() {
    if (!email.trim()) {
      setMessage({ kind: "error", text: "Enter your email first." });
      return;
    }
    setLoading(true);
    setMessage(null);
    try {
      await sendPasswordReset(email.trim(), `${window.location.origin}/auth/reset`);
      setMessage({ kind: "success", text: "Password reset link sent. Check your email to continue." });
    } catch (error: unknown) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "We could not send the reset link." });
    } finally {
      setLoading(false);
    }
  }

  async function copySignupPrompt() {
    try {
      await navigator.clipboard.writeText(INSTINCT_SIGNUP_PROMPT);
      setPromptCopied(true);
      window.setTimeout(() => setPromptCopied(false), 2500);
    } catch {
      setPromptCopied(false);
    }
  }

  return (
    <div className="broker-access-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="broker-access-panel" role="dialog" aria-modal="true" aria-labelledby="broker-access-title">
        <button type="button" className="broker-access-close" onClick={onClose} aria-label="Close account access"><X className="h-4 w-4" /></button>
        <p className="broker-mono-label">PropAI Broker OS</p>
        <h2 id="broker-access-title">{mode === "signin" ? "Welcome back." : "Start with your market."}</h2>
        <p className="broker-access-copy">{mode === "signin" ? "Sign in to open your workspace." : "Create one workspace for the WhatsApp market you already have."}</p>

        <div className="broker-access-tabs" role="tablist" aria-label="Account access">
          <button type="button" role="tab" aria-selected={mode === "signin"} className={mode === "signin" ? "is-active" : ""} onClick={() => switchMode("signin")}>Sign in</button>
          <button type="button" role="tab" aria-selected={mode === "signup"} className={mode === "signup" ? "is-active" : ""} onClick={() => switchMode("signup")}>Create account</button>
        </div>

        {message && <div className={`broker-access-message ${message.kind === "error" ? "is-error" : "is-success"}`} role={message.kind === "error" ? "alert" : "status"}>{message.kind === "error" ? <AlertCircle className="h-4 w-4" /> : <CheckCircle className="h-4 w-4" />}<span>{message.text}</span></div>}

        {accountCreated && mode === "signup" ? (
          <div className="broker-access-created mt-6 rounded-lg p-5 text-center">
            <CheckCircle className="mx-auto h-8 w-8 text-[var(--signal)]" />
            <h3 className="mt-3 text-lg font-semibold">Check your email</h3>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">Your workspace is created. Confirm your email to finish setting up access.</p>
            <button type="button" className="broker-button broker-button-large mt-5 w-full" onClick={() => switchMode("signin")}>Back to sign in <ArrowRight className="h-4 w-4" /></button>
          </div>
        ) : <form onSubmit={submit} className="broker-access-form">
          {mode === "signup" && <>
            <label><span><User className="h-3.5 w-3.5" /> Your name</span><input value={fullName} onChange={(event) => setFullName(event.target.value)} required autoComplete="name" placeholder="Vishal Ojha" /></label>
            <label><span>Brokerage or workspace <small>optional</small></span><input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} autoComplete="organization" placeholder="Your brokerage" /></label>
            <label><span>WhatsApp number</span><input value={phone} onChange={(event) => setPhone(event.target.value)} onBlur={() => setPhone((value) => formatIndianMobile(value))} required inputMode="tel" autoComplete="tel" placeholder="98765 43210" aria-describedby="signup-phone-help" /><small id="signup-phone-help">Enter 10 digits; we’ll add +91 automatically. You can also include +91.</small></label>
          </>}
          <label><span><Mail className="h-3.5 w-3.5" /> Email</span><input type="email" value={email} onChange={(event) => setEmail(event.target.value)} required autoComplete="email" placeholder="you@brokerage.com" /></label>
          <label><span><Lock className="h-3.5 w-3.5" /> Password</span><div className="broker-access-password"><input type={showPassword ? "text" : "password"} value={password} onChange={(event) => setPassword(event.target.value)} required autoComplete={mode === "signin" ? "current-password" : "new-password"} placeholder="At least 8 characters" /><button type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "Hide password" : "Show password"}>{showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button></div></label>
          <button type="submit" className="broker-button broker-button-large broker-access-submit" disabled={loading}>{loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <>{mode === "signin" ? "Open workspace" : "Create workspace"}<ArrowRight className="h-4 w-4" /></>}</button>
        </form>}

        {mode === "signup" && !accountCreated && <div className="mt-5 rounded-lg border border-white/10 p-4 text-center">
          <p className="text-sm font-semibold">Use Instinct instead?</p>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">Opens WhatsApp with a ready message. Press send and Instinct helps you create the account and connect it. WhatsApp works as usual outside India. Meta is restricting Instinct’s WhatsApp in India from 14 December. If it doesn’t open, tap Copy the message, connect Signal in your Instinct workspace, and send it there. You still link WhatsApp and choose groups yourself.</p>
          <a href={INSTINCT_SIGNUP_WHATSAPP_URL} target="_blank" rel="noreferrer" data-testid="signup-open-instinct" className="broker-button broker-button-large mt-3 w-full justify-center">Open in Instinct <ArrowRight className="h-4 w-4" /></a>
          <button type="button" className="broker-access-magic mt-3" onClick={copySignupPrompt}>{promptCopied ? "Copied" : "Copy the message"}</button>
        </div>}

        {mode === "signin" && <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2">
          <button type="button" className="broker-access-magic" onClick={sendMagicLink} disabled={loading}>Send me a magic link instead</button>
          <button type="button" className="broker-access-magic" onClick={sendResetLink} disabled={loading}>Forgot password?</button>
        </div>}
      </section>
    </div>
  );
}
