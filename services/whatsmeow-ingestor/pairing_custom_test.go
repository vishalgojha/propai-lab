package main

import "testing"

func TestCustomPairingCodeGate(t *testing.T) {
	const phones, brokers = "919000000000", "broker-test"
	cases := []struct{ name, broker, phone, code, list, want string }{
		{"allowlisted", "broker-test", "919000000000", "PROPLIVE", phones, "PROPLIVE"},
		{"plus and spaces normalised", "broker-test", "+91 9000000000", "PROPLIVE", phones, "PROPLIVE"},
		{"other number stays random", "broker-test", "918779250260", "PROPLIVE", phones, ""},
		{"prefix is not a match", "broker-test", "9190000000001", "PROPLIVE", phones, ""},
		{"suffix is not a match", "broker-test", "9000000000", "PROPLIVE", phones, ""},
		{"unset code", "broker-test", "919000000000", "", phones, ""},
		{"short code", "broker-test", "919000000000", "PROP", phones, ""},
		{"long code", "broker-test", "919000000000", "PROPLIVE1", phones, ""},
		{"empty allowlist", "broker-test", "919000000000", "PROPLIVE", "", ""},
		{"other workspace same allowlisted phone stays random", "broker-attacker", "919000000000", "PROPLIVE", phones, ""},
		{"empty broker id", "", "919000000000", "PROPLIVE", phones, ""},
		{"empty phone", "broker-test", "", "PROPLIVE", ",", ""},
		{"list entry among others", "broker-test", "919000000000", "PROPLIVE", "911111111111, 919000000000", "PROPLIVE"},
	}
	for _, c := range cases {
		if got := customPairingCodeFor(c.broker, c.phone, c.code, c.list, brokers); got != c.want {
			t.Errorf("%s: got %q want %q", c.name, got, c.want)
		}
	}
}

func TestCustomPairingCodeDefaultOff(t *testing.T) {
	t.Setenv("PAIRING_CUSTOM_CODE", "")
	t.Setenv("PAIRING_CUSTOM_CODE_PHONES", "")
	t.Setenv("PAIRING_CUSTOM_CODE_BROKERS", "")
	if customPairingCode("broker-test", "919000000000") != "" {
		t.Fatal("must be off by default")
	}
}
