package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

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

// The broker id that selects the fixed code must come only from a request that
// passed internal-service authentication, never from the JSON body.
func TestCustomPairingBrokerIDProvenance(t *testing.T) {
	t.Setenv("PROPAI_INTERNAL_TOKEN", "test-token")
	var seen string
	h := internalOnly(func(w http.ResponseWriter, r *http.Request) {
		seen = brokerIDFromRequest(r)
		var body struct {
			Phone string `json:"phone"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
	}, false)

	// 1) no token: rejected even when claiming the allowlisted broker id
	req := httptest.NewRequest(http.MethodPost, "/pair-code/start", strings.NewReader(`{"phone":"919000000000"}`))
	req.Header.Set("X-Broker-Id", "broker-test")
	rec := httptest.NewRecorder()
	h(rec, req)
	if rec.Code != http.StatusUnauthorized || seen != "" {
		t.Fatalf("unauthenticated request reached handler: code=%d seen=%q", rec.Code, seen)
	}

	// 2) token and header: broker id is the header value
	req = httptest.NewRequest(http.MethodPost, "/pair-code/start", strings.NewReader(`{"phone":"919000000000"}`))
	req.Header.Set("X-PropAI-Internal-Token", "test-token")
	req.Header.Set("X-Broker-Id", "broker-real")
	h(httptest.NewRecorder(), req)
	if seen != "broker-real" {
		t.Fatalf("seen %q", seen)
	}

	// 3) a broker_id inside the JSON body is ignored
	req = httptest.NewRequest(http.MethodPost, "/pair-code/start", strings.NewReader(`{"phone":"919000000000","broker_id":"broker-test"}`))
	req.Header.Set("X-PropAI-Internal-Token", "test-token")
	req.Header.Set("X-Broker-Id", "broker-real")
	h(httptest.NewRecorder(), req)
	if seen != "broker-real" {
		t.Fatalf("body broker_id influenced the broker: %q", seen)
	}
	if customPairingCodeFor(seen, "919000000000", "PROPLIVE", "919000000000", "broker-test") != "" {
		t.Fatal("a non-allowlisted authenticated broker got the fixed code")
	}
}
