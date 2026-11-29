package main

import (
	"testing"
	"time"
)

func TestFixedCodeGrantDefaultOff(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "PROPLIVE")
	t.Setenv("PAIRING_CUSTOM_CODE_API_CONTROLLED", "")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "")
	if grantFixedCode("b1", "919000000001") {
		t.Fatal("grant must be refused when API control is not enabled")
	}
	if got := customPairingCode("b1", "919000000001"); got != "" {
		t.Fatalf("got %q want random (empty)", got)
	}
}

func TestFixedCodeGrantSingleUseAndExpiry(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "PROPLIVE")
	t.Setenv("PAIRING_CUSTOM_CODE_API_CONTROLLED", "1")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "")
	if !grantFixedCode("b1", "919000000001") {
		t.Fatal("grant should be accepted")
	}
	if got := customPairingCode("b1", "919000000001"); got != "PROPLIVE" {
		t.Fatalf("granted broker got %q", got)
	}
	if got := customPairingCode("b1", "919000000001"); got != "" {
		t.Fatalf("grant must be single use, got %q", got)
	}
	grantFixedCode("b2", "919000000001")
	if consumeFixedCodeGrant("b2", "919000000001", time.Now().Add(fixedCodeGrantTTL+time.Second)) {
		t.Fatal("expired grant must not be honoured")
	}
	grantFixedCode("b3", "919000000001")
	if consumeFixedCodeGrant("b4", "919000000001", time.Now()) {
		t.Fatal("grant for another broker must not apply")
	}
	if !consumeFixedCodeGrant("b3", "919000000001", time.Now()) {
		t.Fatal("own grant should apply")
	}
}

func TestFixedCodeGrantNeedsWellFormedCode(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "SHORT")
	t.Setenv("PAIRING_CUSTOM_CODE_API_CONTROLLED", "1")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "")
	grantFixedCode("b1", "919000000001")
	if got := customPairingCode("b1", "919000000001"); got != "" {
		t.Fatalf("malformed code must not be used, got %q", got)
	}
}

func TestPairedPhoneMatches(t *testing.T) {
	cases := []struct {
		req, paired string
		want        bool
	}{
		{"919000000000", "919000000000", true},
		{"+91 9000000000", "919000000000", true},
		{"919000000000", "918779250260", false},
		{"919000000000", "", false},
		{"", "918779250260", true},
	}
	for _, c := range cases {
		if got := pairedPhoneMatches(c.req, c.paired); got != c.want {
			t.Errorf("req=%q paired=%q got %v want %v", c.req, c.paired, got, c.want)
		}
	}
}

func TestFixedCodeGrantBoundToExactPhone(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "PROPLIVE")
	t.Setenv("PAIRING_CUSTOM_CODE_API_CONTROLLED", "1")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "")
	if !grantFixedCode("b1", "+91 90000 00001") {
		t.Fatal("grant should be accepted")
	}
	if got := customPairingCode("b1", "919000000002"); got != "" {
		t.Fatalf("grant for another number must not apply, got %q", got)
	}
	if got := customPairingCode("b1", "919000000001"); got != "" {
		t.Fatalf("a mismatched attempt consumes the grant, got %q", got)
	}
	if grantFixedCode("b1", "") {
		t.Fatal("grant without a phone must be refused")
	}
}

func TestCustomCodePairScopedNoCrossCombination(t *testing.T) {
	pairs := "bA:919000000001,bB:919000000002"
	if customPairingCodeForPair("bA", "919000000001", "PROPLIVE", pairs) == "" || customPairingCodeForPair("bB", "+91 90000 00002", "PROPLIVE", pairs) == "" {
		t.Fatal("exact pairs must match")
	}
	if customPairingCodeForPair("bA", "919000000002", "PROPLIVE", pairs) != "" || customPairingCodeForPair("bB", "919000000001", "PROPLIVE", pairs) != "" {
		t.Fatal("cross combination must be refused")
	}
	t.Setenv("PAIRING_CUSTOM_CODE", "PROPLIVE")
	t.Setenv("PAIRING_CUSTOM_CODE_PAIRS", pairs)
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "919000000001,919000000002")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "bA,bB")
	if customPairingCode("bA", "919000000002") != "" {
		t.Fatal("legacy lists must not widen when pairs are set")
	}
}
