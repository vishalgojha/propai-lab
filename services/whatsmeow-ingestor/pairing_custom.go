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
func customPairingCode(phone string) string {
	return customPairingCodeFor(phone, os.Getenv("PAIRING_CUSTOM_CODE"), os.Getenv("PAIRING_CUSTOM_CODE_PHONES"))
}

func customPairingCodeFor(phone, code, allowlist string) string {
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

func digitsOnly(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return b.String()
}
