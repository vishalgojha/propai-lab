package main

import (
	"os"
	"strings"
	"sync"
	"time"
)

// Custom fixed pairing code, gated to an explicit phone allowlist.
// Default (env unset): every number gets WhatsMeow's random code, unchanged.
//
//	PAIRING_CUSTOM_CODE=PROPLIVE            exactly 8 characters
//	PAIRING_CUSTOM_CODE_PHONES=9198...,...  digits only, comma separated
//	PAIRING_CUSTOM_CODE_BROKERS=id1,id2     authenticated workspace broker ids
//
// BOTH allowlists must match. The phone number alone is typed by whoever
// requests pairing and is not proof of ownership; the broker id comes from the
// authenticated PropAI workspace session, so only the named test workspace can
// trigger the fixed code.
func customPairingCode(brokerID, phone string) string {
	if code := customPairingCodeFor(brokerID, phone, os.Getenv("PAIRING_CUSTOM_CODE"),
		os.Getenv("PAIRING_CUSTOM_CODE_PHONES"), os.Getenv("PAIRING_CUSTOM_CODE_BROKERS")); code != "" {
		return code
	}
	if consumeFixedCodeGrant(brokerID, time.Now()) {
		return fixedCodeValue()
	}
	return ""
}

func customPairingCodeFor(brokerID, phone, code, allowlist, brokers string) string {
	brokerID = strings.TrimSpace(brokerID)
	if brokerID == "" || !listContains(brokers, brokerID) {
		return ""
	}
	code = strings.TrimSpace(code)
	if len(code) != 8 || strings.ContainsAny(code, " \t\r\n") {
		return ""
	}
	want := digitsOnly(phone)
	if want == "" {
		return ""
	}
	for _, entry := range strings.Split(allowlist, ",") {
		if d := digitsOnly(entry); d != "" && d == want {
			return code
		}
	}
	return ""
}

func listContains(list, want string) bool {
	for _, e := range strings.Split(list, ",") {
		if strings.TrimSpace(e) == want {
			return true
		}
	}
	return false
}

func digitsOnly(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// API-controlled grant. Default OFF. When PAIRING_CUSTOM_CODE_API_CONTROLLED=1
// the PropAI API may send X-Pairing-Fixed-Code: 1 on /pair-code/start (the
// route is internal-token only). The API sends it only after its own controls
// pass (authenticated member, one pending request per number, rate limits).
// The grant is single use, per broker id, and expires after two minutes.
var fixedCodeGrants sync.Map // broker id -> time.Time

const fixedCodeGrantTTL = 2 * time.Minute

func apiControlledFixedCodeEnabled() bool {
	return strings.TrimSpace(os.Getenv("PAIRING_CUSTOM_CODE_API_CONTROLLED")) == "1"
}

func grantFixedCode(brokerID string) bool {
	brokerID = strings.TrimSpace(brokerID)
	if brokerID == "" || !apiControlledFixedCodeEnabled() {
		return false
	}
	fixedCodeGrants.Store(brokerID, time.Now())
	return true
}

func consumeFixedCodeGrant(brokerID string, now time.Time) bool {
	v, ok := fixedCodeGrants.LoadAndDelete(strings.TrimSpace(brokerID))
	if !ok || !apiControlledFixedCodeEnabled() {
		return false
	}
	at, _ := v.(time.Time)
	return !at.IsZero() && now.Sub(at) <= fixedCodeGrantTTL
}

// fixedCodeValue returns the configured code only when it is well formed.
func fixedCodeValue() string {
	code := strings.TrimSpace(os.Getenv("PAIRING_CUSTOM_CODE"))
	if len(code) != 8 || strings.ContainsAny(code, " \t\r\n") {
		return ""
	}
	return code
}

// pairedPhoneMatches reports whether the number WhatsApp authenticated at
// PairSuccess is the number the pairing request was started for. An empty
// request means no code pairing was requested (QR), which is not checked here.
func pairedPhoneMatches(requested, paired string) bool {
	r := digitsOnly(requested)
	if r == "" {
		return true
	}
	return r == digitsOnly(paired)
}
