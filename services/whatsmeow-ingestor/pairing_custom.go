package main

import (
	"os"
	"strings"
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
	return customPairingCodeFor(brokerID, phone, os.Getenv("PAIRING_CUSTOM_CODE"),
		os.Getenv("PAIRING_CUSTOM_CODE_PHONES"), os.Getenv("PAIRING_CUSTOM_CODE_BROKERS"))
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
