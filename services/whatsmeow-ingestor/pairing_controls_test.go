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

func TestAdmissionSingleFlightAndLimits(t *testing.T) {
	a := &admissionState{pending: map[string]admissionPending{}, byNumber: map[string][]time.Time{}, byBroker: map[string][]time.Time{}}
	now := time.Now()
	if ok, _, _ := a.admit("bA", "+91 90000 00001", now); !ok {
		t.Fatal("first request admitted")
	}
	if ok, st, _ := a.admit("bB", "919000000001", now.Add(time.Second)); ok || st != 409 {
		t.Fatalf("other broker same number must be refused 409, got ok=%v st=%d", ok, st)
	}
	if ok, _, _ := a.admit("bA", "919000000001", now.Add(2*time.Second)); !ok {
		t.Fatal("same broker retry is the same request")
	}
	if ok, _, _ := a.admit("bB", "919000000001", now.Add(4*time.Minute)); !ok {
		t.Fatal("pending expires")
	}
	a.release("bB", "919000000001")
	if ok, _, _ := a.admit("bC", "919000000001", now.Add(4*time.Minute+time.Second)); !ok {
		t.Fatal("released number is free")
	}
	a.release("bC", "919000000001")
	if ok, st, _ := a.admit("bD", "919000000001", now.Add(4*time.Minute+2*time.Second)); ok || st != 429 {
		t.Fatalf("per-number limit (3 per window) must refuse 429, got ok=%v st=%d", ok, st)
	}
	for i := 0; i < 5; i++ {
		a.admit("bZ", "91900000010"+string(rune('0'+i)), now.Add(time.Duration(i)*time.Second))
		a.release("bZ", "91900000010"+string(rune('0'+i)))
	}
	if ok, st, _ := a.admit("bZ", "919000000200", now.Add(10*time.Second)); ok || st != 429 {
		t.Fatalf("per-broker limit must refuse 429, got ok=%v st=%d", ok, st)
	}
}

func TestLegacyAllowlistTraversesAdmission(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "PROPLIVE")
	t.Setenv("PAIRING_CUSTOM_CODE_PAIRS", "")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "919000000001")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "bA")
	if !legacyFixedCodeApplies("bA", "919000000001") {
		t.Fatal("legacy allowlist match must be detected")
	}
	if legacyFixedCodeApplies("bB", "919000000001") || legacyFixedCodeApplies("bA", "919000000009") {
		t.Fatal("non-matching pair must not count as legacy")
	}
}
