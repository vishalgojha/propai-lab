package main

import "testing"

func TestCustomPairingCodeGate(t *testing.T) {
	const phones = "919000000000"
	cases := []struct{ name, phone, code, list, want string }{
		{"allowlisted", "919000000000", "PROPLIVE", phones, "PROPLIVE"},
		{"plus and spaces normalised", "+91 9000000000", "PROPLIVE", phones, "PROPLIVE"},
		{"other number stays random", "918779250260", "PROPLIVE", phones, ""},
		{"prefix is not a match", "9190000000001", "PROPLIVE", phones, ""},
		{"suffix is not a match", "9000000000", "PROPLIVE", phones, ""},
		{"unset code", "919000000000", "", phones, ""},
		{"short code", "919000000000", "PROP", phones, ""},
		{"long code", "919000000000", "PROPLIVE1", phones, ""},
		{"empty allowlist", "919000000000", "PROPLIVE", "", ""},
		{"empty phone", "", "PROPLIVE", ",", ""},
		{"list entry among others", "919000000000", "PROPLIVE", "911111111111, 919000000000", "PROPLIVE"},
	}
	for _, c := range cases {
		if got := customPairingCodeFor(c.phone, c.code, c.list); got != c.want {
			t.Errorf("%s: got %q want %q", c.name, got, c.want)
		}
	}
}

func TestCustomPairingCodeDefaultOff(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	if customPairingCode("919000000000") != "" {
		t.Fatal("must be off by default")
	}
}
